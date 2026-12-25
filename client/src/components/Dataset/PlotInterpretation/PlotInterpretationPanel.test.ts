import { createTestingPinia } from "@pinia/testing";
import { getLocalVue } from "@tests/vitest/helpers";
import { mount } from "@vue/test-utils";
import flushPromises from "flush-promises";
import { setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HttpResponse, useServerMock } from "@/api/client/__mocks__";
import { copy } from "@/utils/clipboard";

import PlotInterpretationPanel from "./PlotInterpretationPanel.vue";

vi.mock("@/utils/clipboard", () => ({ copy: vi.fn() }));

const { server, http } = useServerMock();

const EXPLAIN = '[data-description="explain plot button"]';
const QUESTION = '[data-description="plot question"]';
const ASK = '[data-description="ask plot question button"]';
const ERROR = '[data-description="plot explanation error"]';
const ANSWER = '[data-description="plot answer"]';
const NOTICE = '[data-description="plot data notice"]';

const INTERPRETATION = {
    answer: "",
    plot_type: "volcano plot",
    summary: "Shows changes in expression.",
    findings: [
        { statement: "TP53 is lowest.", basis: "table" },
        { statement: "Points are symmetric.", basis: "image" },
    ],
    quality_concerns: ["Axis is cut off."],
    cannot_conclude: ["Whether TP53 causes the change."],
    confidence: "medium",
};

function agentResponse(interpretation: object | null = INTERPRETATION, metadata = {}, content = "Explanation text") {
    return {
        content,
        confidence: "medium" as const,
        agent_type: "plot_interpretation",
        suggestions: [],
        metadata: {
            ...(interpretation ? { interpretation } : {}),
            data_sources: [{ name: "de results", rows: 12000, complete: true }],
            pages: 1,
            ...metadata,
        },
    };
}

describe("PlotInterpretationPanel", () => {
    let requests: any[];

    beforeEach(() => {
        requests = [];
        localStorage.clear();
        vi.mocked(copy).mockClear();
        setActivePinia(createTestingPinia({ createSpy: vi.fn }));
    });

    function reply(...responses: ReturnType<typeof agentResponse>[]) {
        server.use(
            http.post("/api/ai/agents/plot-interpretation", async ({ request, response }) => {
                requests.push(await request.json());
                return response(200).json(responses[Math.min(requests.length, responses.length) - 1]!);
            }),
        );
    }

    function mountPanel() {
        return mount(PlotInterpretationPanel as object, {
            propsData: { datasetId: "plot_id" },
            localVue: getLocalVue(),
        });
    }

    it("says what is sent, and sends nothing until asked", async () => {
        reply(agentResponse());
        const wrapper = mountPanel();
        await flushPromises();
        expect(wrapper.find(NOTICE).text()).toContain("sample rows");
        expect(requests).toHaveLength(0);
    });

    it("shows findings with their evidence, concerns and limits", async () => {
        reply(agentResponse());
        const wrapper = mountPanel();
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();

        expect(requests).toEqual([{ dataset_id: "plot_id", query: null, language: "English", previous: [] }]);
        const findings = wrapper.findAll('[data-description="plot findings"] li');
        expect(findings.at(0).text()).toContain("From data");
        expect(findings.at(1).text()).toContain("Read from plot");
        expect(wrapper.find('[data-description="plot concerns"]').text()).toContain("Axis is cut off.");
        expect(wrapper.find('[data-description="plot limits"]').text()).toContain("Whether TP53 causes the change.");
        const basis = wrapper.find('[data-description="plot basis"]').text();
        expect(basis).toContain("Medium confidence");
        expect(basis).toContain("de results");
        expect(basis).not.toContain("first rows");
    });

    it("warns when the explanation rests on the image, a partial table or one page", async () => {
        reply(
            agentResponse(INTERPRETATION, { data_sources: [], pages: 3 }),
            agentResponse(INTERPRETATION, { data_sources: [{ name: "big", rows: 5, complete: false }] }),
        );
        const wrapper = mountPanel();
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();
        expect(wrapper.find('[data-description="plot basis"]').text()).toContain("image only");
        expect(wrapper.find('[data-description="plot basis"]').text()).toContain("first of 3 pages");

        await wrapper.find(QUESTION).setValue("And now?");
        await wrapper.find(ASK).trigger("click");
        await flushPromises();
        expect(wrapper.findAll(ANSWER).at(1).text()).toContain("only the first rows");
    });

    it("sends earlier answers with a follow-up and leads with the reply", async () => {
        reply(agentResponse(), agentResponse({ ...INTERPRETATION, answer: "EGFR rises most." }, {}, "Second"));
        const wrapper = mountPanel();
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();
        const scrolledTo: Element[] = [];
        Element.prototype.scrollIntoView = function () {
            scrolledTo.push(this);
        };
        await wrapper.find(QUESTION).setValue("  Which rises most? ");
        await wrapper.find(ASK).trigger("click");
        await flushPromises();
        expect(scrolledTo.pop()).toBe(wrapper.findAll(ANSWER).at(1).element);

        expect(requests[1].query).toBe("Which rises most?");
        expect(requests[1].previous).toEqual([{ query: "Explain this plot.", answer: "Explanation text" }]);
        const followUp = wrapper.findAll(ANSWER).at(1).text();
        expect(followUp).toContain("EGFR rises most.");
        expect(followUp).not.toContain("volcano plot");
        expect((wrapper.find(QUESTION).element as HTMLTextAreaElement).value).toBe("");
    });

    it("asks in the chosen language", async () => {
        reply(agentResponse());
        const wrapper = mountPanel();
        await wrapper.find("select").setValue("Hindi");
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();
        expect(requests[0].language).toBe("Hindi");
    });

    it("does not send an empty question", async () => {
        reply(agentResponse());
        const wrapper = mountPanel();
        await wrapper.find(QUESTION).setValue("   ");
        await wrapper.find(QUESTION).trigger("keydown.enter");
        await flushPromises();
        expect(requests).toHaveLength(0);
    });

    it("shows request errors and keeps the question", async () => {
        server.use(
            http.post("/api/ai/agents/plot-interpretation", ({ response }) =>
                response("4XX").json({ err_msg: "This PDF could not be read.", err_code: 400 }, { status: 400 }),
            ),
        );
        const wrapper = mountPanel();
        await wrapper.find(QUESTION).setValue("Why?");
        await wrapper.find(ASK).trigger("click");
        await flushPromises();
        expect(wrapper.find(ERROR).text()).toContain("This PDF could not be read.");
        expect((wrapper.find(QUESTION).element as HTMLTextAreaElement).value).toBe("Why?");
    });

    it("recovers if the server can't be reached", async () => {
        server.use(http.untyped.post("/api/ai/agents/plot-interpretation", () => HttpResponse.error()));
        const wrapper = mountPanel();
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();
        expect(wrapper.find(ERROR).exists()).toBe(true);
        expect(wrapper.find('[data-description="plot explanation loading"]').exists()).toBe(false);
    });

    it("shows the reason when the AI service is unavailable", async () => {
        reply(agentResponse(null, { fallback: true }, "The AI service is unavailable."));
        const wrapper = mountPanel();
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();
        expect(wrapper.find(ERROR).text()).toBe("The AI service is unavailable.");
        expect(wrapper.find(ANSWER).exists()).toBe(false);
    });

    it("copies the answers and starts over", async () => {
        reply(agentResponse());
        const wrapper = mountPanel();
        await wrapper.find(EXPLAIN).trigger("click");
        await flushPromises();
        await wrapper.find('[data-description="copy plot explanation"]').trigger("click");
        expect(vi.mocked(copy).mock.calls[0]![0]).toBe("Explanation text");
        await wrapper.find('[data-description="restart plot explanation"]').trigger("click");
        expect(wrapper.find(ANSWER).exists()).toBe(false);
        expect(wrapper.find(NOTICE).exists()).toBe(true);
    });
});
