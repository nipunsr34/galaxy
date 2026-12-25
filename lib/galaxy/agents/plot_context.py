"""
Context gathering for the plot interpretation agent.

Collects what a model needs to explain a plot: the image, the tool and parameters
that drew it, and statistics computed from the tables it was drawn from. Models
misread values from pixels, so numbers are computed here rather than left to them.

Everything here enforces dataset permissions for the requesting user. In particular
a plot may be shared while the tables behind it are not, so each input is checked
separately and silently withheld (only counted) when the user can't access it.
"""

import csv
import io
import json
import logging
import math
import re
from collections import Counter
from dataclasses import (
    dataclass,
    field,
)
from typing import (
    Any,
    Optional,
    TYPE_CHECKING,
)

from PIL import (
    Image,
    UnidentifiedImageError,
)

from galaxy.datatypes.tabular import TabularData
from galaxy.exceptions import (
    MessageException,
    RequestParameterInvalidException,
)
from galaxy.managers.context import ProvidesUserContext
from galaxy.managers.hdas import HDAManager
from galaxy.model import (
    HistoryDatasetAssociation,
    Job,
)
from galaxy.util.compression_utils import get_fileobj

if TYPE_CHECKING:
    from galaxy.managers.jobs import JobManager

log = logging.getLogger(__name__)

SUPPORTED_IMAGE_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}
# Formats every supported provider accepts as-is; the others are re-encoded to PNG.
PASSTHROUGH_IMAGE_FORMATS = {"PNG", "JPEG"}
MAX_IMAGE_EDGE = 2000
MAX_IMAGE_PIXELS = 100_000_000
# Providers commonly cap base64 images at 5 MB, which is ~3.7 MB of raw bytes.
MAX_IMAGE_BYTES = 3_500_000

MAX_TABLES = 3
MAX_TABLE_BYTES = 10_000_000
MAX_COLUMNS = 40
SAMPLE_ROWS = 5
MAX_CELL_LENGTH = 80
NUMERIC_COLUMN_THRESHOLD = 0.9
TOP_VALUES = 5
MISSING_VALUES = {"", "na", "n/a", "nan", "null", "none", "."}

MAX_PARAMETERS_LENGTH = 4000
INTERNAL_PARAMETERS = {"chromInfo", "dbkey"}
SENSITIVE_PARAMETER = re.compile(r"passw|secret|token|credential|api_?key", re.IGNORECASE)


@dataclass
class PlotContext:
    """Everything sent to the model about a single plot."""

    name: str
    image: bytes
    media_type: str
    tool: Optional[dict[str, Any]] = None
    tables: list[dict[str, Any]] = field(default_factory=list)
    # Inputs that exist but could not be used, e.g. not accessible to this user or not tabular.
    unavailable_inputs: int = 0


def gather_plot_context(
    trans: ProvidesUserContext, dataset_id: int, job_manager: Optional["JobManager"] = None
) -> PlotContext:
    """Load a plot and its provenance, raising a MessageException if the user can't view it."""
    hda_manager = trans.app[HDAManager]
    hda = hda_manager.get_accessible(dataset_id, trans.user)
    hda_manager.ensure_dataset_on_disk(trans, hda)
    if not hda.is_ok:
        raise RequestParameterInvalidException("This dataset did not finish successfully, so it can't be interpreted.")

    image, media_type = load_image(hda.get_file_name())
    context = PlotContext(name=hda.name or "plot", image=image, media_type=media_type)

    job = _get_accessible_creating_job(trans, hda, job_manager)
    if job:
        context.tool = {
            "tool_id": job.tool_id,
            "tool_version": job.tool_version,
            "parameters": clean_parameters({p.name: p.value for p in job.parameters}),
        }
        _add_input_tables(trans, hda_manager, job, context)
    return context


def _get_accessible_creating_job(
    trans: ProvidesUserContext, hda: HistoryDatasetAssociation, job_manager: Optional["JobManager"]
) -> Optional[Job]:
    job = hda.creating_job
    if job is None or job_manager is None:
        return None
    try:
        return job_manager.get_accessible_job(trans, job.id)
    except MessageException:
        log.debug("Creating job of dataset %s is not accessible, omitting provenance", hda.id)
        return None


def _add_input_tables(trans: ProvidesUserContext, hda_manager: HDAManager, job: Job, context: PlotContext) -> None:
    seen: set[int] = set()
    for association in job.input_datasets:
        hda = association.dataset
        if hda is None or hda.id in seen:
            continue
        seen.add(hda.id)
        usable = (
            len(context.tables) < MAX_TABLES
            and hda.is_ok
            and not (hda.deleted or hda.purged)
            and isinstance(hda.datatype, TabularData)
            and hda_manager.is_accessible(hda, trans.user)
        )
        table = None
        if usable:
            try:
                table = summarize_table(hda.get_file_name(), delimiter="," if "csv" in hda.extension else "\t")
            except (OSError, EOFError, csv.Error) as e:
                log.warning("Could not summarize input dataset %s for plot interpretation: %s", hda.id, e)
        if table:
            context.tables.append({"name": hda.name, "input": association.name, **table})
        else:
            context.unavailable_inputs += 1


def load_image(path: str) -> tuple[bytes, str]:
    """Return image bytes and media type, shrinking or re-encoding only when needed.

    The format is detected from the content, not from the dataset's extension.
    """
    unsupported = RequestParameterInvalidException(
        "Only PNG, JPEG, GIF and WebP plots can be interpreted. Re-run the tool with PNG output if it offers one."
    )
    try:
        with Image.open(path, formats=list(SUPPORTED_IMAGE_FORMATS)) as image:
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:
                raise RequestParameterInvalidException(f"This image is too large to interpret ({width}x{height}).")
            transparent = "A" in image.getbands() or "transparency" in image.info
            if image.format in PASSTHROUGH_IMAGE_FORMATS and max(width, height) <= MAX_IMAGE_EDGE and not transparent:
                with open(path, "rb") as fh:
                    data = fh.read(MAX_IMAGE_BYTES + 1)
                if len(data) <= MAX_IMAGE_BYTES:
                    image.load()  # reject truncated files here instead of at the provider
                    return data, SUPPORTED_IMAGE_FORMATS[image.format]
            return _reencode(image)
    except UnidentifiedImageError:
        raise unsupported
    except (Image.DecompressionBombError, OSError, SyntaxError) as e:
        log.warning("Could not read plot image: %s", e)
        raise RequestParameterInvalidException("This image could not be read. It may be damaged or incomplete.")


def _reencode(image: Image.Image) -> tuple[bytes, str]:
    # Flatten on white: axis labels are usually black and vanish if transparency is rendered as black.
    rgba = image.convert("RGBA")
    flattened = Image.new("RGB", rgba.size, "white")
    flattened.paste(rgba, mask=rgba.getchannel("A"))
    flattened.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
    buffer = io.BytesIO()
    flattened.save(buffer, format="PNG", optimize=True)
    if buffer.tell() <= MAX_IMAGE_BYTES:
        return buffer.getvalue(), "image/png"
    buffer = io.BytesIO()
    flattened.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue(), "image/jpeg"


def clean_parameters(raw: dict[str, Any]) -> dict[str, Any]:
    """Drop internal, sensitive and dataset-reference values from stored job parameters."""
    decoded: dict[str, Any] = {}
    for name, value in raw.items():
        try:
            decoded[name] = json.loads(value) if isinstance(value, str) else value
        except ValueError:
            decoded[name] = value
    cleaned = _clean_value(decoded)
    if len(json.dumps(cleaned, default=str)) > MAX_PARAMETERS_LENGTH:
        # Keep the simple settings, which are the ones that explain a plot (cutoffs, titles, ...).
        cleaned = {k: v for k, v in cleaned.items() if not isinstance(v, (dict, list))}
        while cleaned and len(json.dumps(cleaned, default=str)) > MAX_PARAMETERS_LENGTH:
            cleaned.popitem()
    return cleaned


def _is_dataset_reference(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if "src" in value and "id" in value:
        return True
    values = value.get("values")
    return isinstance(values, list) and bool(values) and all(_is_dataset_reference(v) for v in values)


def _clean_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _clean_value(v)
            for k, v in value.items()
            if not str(k).startswith("__")
            and k not in INTERNAL_PARAMETERS
            and not SENSITIVE_PARAMETER.search(str(k))
            and not _is_dataset_reference(v)
        }
    if isinstance(value, list):
        return [_clean_value(v) for v in value if not _is_dataset_reference(v)]
    if isinstance(value, str):
        return _clip(value, 300)
    return value


def _clip(value: str, length: int = MAX_CELL_LENGTH) -> str:
    return value if len(value) <= length else f"{value[:length]}..."


def _to_number(cell: str) -> Optional[float]:
    # float() accepts "1_000", but in identifiers the underscore is not a digit separator.
    if "_" in cell:
        return None
    try:
        number = float(cell)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _is_missing(cell: str) -> bool:
    return cell.strip().lower() in MISSING_VALUES


def summarize_table(path: str, delimiter: str = "\t") -> Optional[dict[str, Any]]:
    """Summarize a delimited file: columns with statistics plus a few sample rows.

    Reads at most MAX_TABLE_BYTES. When that cuts the file short, ``complete`` is False and
    all counts and statistics describe only the rows that were read.
    """
    with get_fileobj(path, "rb") as fh:
        data = fh.read(MAX_TABLE_BYTES + 1)
    complete = len(data) <= MAX_TABLE_BYTES
    if not complete:
        data = data[:MAX_TABLE_BYTES].rpartition(b"\n")[0]
    lines = [line for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()]

    comments = []
    while lines and lines[0].startswith("#"):
        comments.append(lines.pop(0))
    rows = list(
        csv.reader(lines, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL if delimiter == "," else csv.QUOTE_NONE)
    )
    if not rows:
        return None

    header, rows = _split_header(comments, rows, delimiter)
    if not rows:
        return None
    width = max(len(row) for row in rows)
    names = [_clip(name.strip().strip('"')) for name in header] if header else []
    names += [f"column {i + 1}" for i in range(len(names), width)]

    labels = _label_column(rows, width)
    return {
        "rows": len(rows),
        "complete": complete,
        "total_columns": width,
        "columns": [_summarize_column(names[i], i, rows, labels) for i in range(min(width, MAX_COLUMNS))],
        "sample_rows": [[_clip(cell) for cell in row[:MAX_COLUMNS]] for row in rows[:SAMPLE_ROWS]],
    }


def _split_header(
    comments: list[str], rows: list[list[str]], delimiter: str
) -> tuple[Optional[list[str]], list[list[str]]]:
    first = rows[0]
    if comments and len(first) > 1:
        candidate = comments[-1].lstrip("#").split(delimiter)
        if len(candidate) == len(first):
            return candidate, rows
    if len(rows) > 1 and not any(_to_number(cell) is not None for cell in first):
        # R's write.table omits the header cell above row names.
        if len(first) == len(rows[1]) - 1:
            return ["row name", *first], rows[1:]
        if any(_to_number(cell) is not None for row in rows[1:SAMPLE_ROWS] for cell in row):
            return first, rows[1:]
    return None, rows


def _cell(row: list[str], index: int) -> str:
    return row[index].strip().strip('"') if index < len(row) else ""


def _label_column(rows: list[list[str]], width: int) -> Optional[int]:
    """Index of the first column that looks like row identifiers, e.g. gene names."""
    sample = rows[:1000]
    for index in range(min(width, MAX_COLUMNS)):
        values = [_cell(row, index) for row in sample]
        if all(v and _to_number(v) is None for v in values) and len(set(values)) == len(values):
            return index
    return None


def _summarize_column(name: str, index: int, rows: list[list[str]], label_index: Optional[int]) -> dict[str, Any]:
    present = [(_cell(row, index), row) for row in rows if not _is_missing(_cell(row, index))]
    summary: dict[str, Any] = {"name": name, "missing": len(rows) - len(present)}
    numbers = [(number, row) for cell, row in present if (number := _to_number(cell)) is not None]

    if present and len(numbers) >= NUMERIC_COLUMN_THRESHOLD * len(present):
        ordered = sorted(number for number, _ in numbers)
        summary.update(
            type="number",
            min=ordered[0],
            q1=_quantile(ordered, 0.25),
            median=_quantile(ordered, 0.5),
            q3=_quantile(ordered, 0.75),
            max=ordered[-1],
            non_numeric=len(present) - len(numbers),
        )
        if label_index is not None and label_index != index:
            summary["min_at"] = _clip(_cell(min(numbers, key=lambda n: n[0])[1], label_index))
            summary["max_at"] = _clip(_cell(max(numbers, key=lambda n: n[0])[1], label_index))
    else:
        counts = Counter(cell for cell, _ in present)
        summary.update(type="text", distinct=len(counts))
        if len(counts) < len(present):
            summary["most_common"] = {_clip(value): count for value, count in counts.most_common(TOP_VALUES)}
    return summary


def _quantile(ordered: list[float], q: float) -> float:
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)
