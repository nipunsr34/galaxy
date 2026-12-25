<script setup lang="ts">
import {
    faChartBar,
    faCheckDouble,
    faExclamationTriangle,
    faQuestionCircle,
    faTable,
} from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/vue-fontawesome";
import { computed } from "vue";

import type { PlotAnswer } from "./types";

interface Props {
    answer: PlotAnswer;
    /** Follow-ups lead with the reply and leave out the plot type and summary already shown */
    followUp?: boolean;
}

const props = withDefaults(defineProps<Props>(), {
    followUp: false,
});

const EVIDENCE = {
    image: { icon: faChartBar, label: "Read from plot", title: "Estimated from the image" },
    table: { icon: faTable, label: "From data", title: "Taken from the data behind the plot" },
    both: { icon: faCheckDouble, label: "Plot and data", title: "Seen in the plot and supported by its data" },
};
const CONFIDENCE = {
    low: "Low confidence",
    medium: "Medium confidence",
    high: "High confidence",
};

const interpretation = computed(() => props.answer.interpretation);
const showOverview = computed(() => !props.followUp || !interpretation.value.answer);
const partialData = computed(() => props.answer.dataSources.some((source) => !source.complete));
</script>

<template>
    <article class="plot-answer" data-description="plot answer">
        <p v-if="answer.query" class="question" dir="auto">{{ answer.query }}</p>

        <p v-if="interpretation.answer" class="reply" dir="auto">{{ interpretation.answer }}</p>
        <template v-if="showOverview">
            <h3 class="plot-type" dir="auto">{{ interpretation.plot_type }}</h3>
            <p dir="auto">{{ interpretation.summary }}</p>
        </template>

        <section v-if="interpretation.findings.length" data-description="plot findings">
            <h4 v-localize>Key findings</h4>
            <ul class="findings">
                <li v-for="(finding, index) in interpretation.findings" :key="index" dir="auto">
                    {{ finding.statement }}
                    <span class="evidence" :class="`evidence-${finding.basis}`" :title="EVIDENCE[finding.basis].title">
                        <FontAwesomeIcon :icon="EVIDENCE[finding.basis].icon" fixed-width />
                        {{ EVIDENCE[finding.basis].label }}
                    </span>
                </li>
            </ul>
        </section>

        <section v-if="interpretation.quality_concerns.length" class="concerns" data-description="plot concerns">
            <h4>
                <FontAwesomeIcon :icon="faExclamationTriangle" fixed-width />
                <span v-localize>Check these</span>
            </h4>
            <ul>
                <li v-for="(concern, index) in interpretation.quality_concerns" :key="index" dir="auto">
                    {{ concern }}
                </li>
            </ul>
        </section>

        <section v-if="interpretation.cannot_conclude.length" data-description="plot limits">
            <h4>
                <FontAwesomeIcon :icon="faQuestionCircle" fixed-width />
                <span v-localize>What this plot can't tell you</span>
            </h4>
            <ul>
                <li v-for="(limit, index) in interpretation.cannot_conclude" :key="index" dir="auto">{{ limit }}</li>
            </ul>
        </section>

        <footer class="basis" data-description="plot basis">
            <span class="confidence">{{ CONFIDENCE[interpretation.confidence] }}</span>
            <span v-if="answer.dataSources.length">
                Based on the plot and
                <template v-for="(source, index) in answer.dataSources">
                    <template v-if="index">, </template>
                    <strong :key="index">{{ source.name }}</strong> ({{ source.rows.toLocaleString() }} rows)
                </template>
            </span>
            <span v-else>Based on the image only, so values are estimates</span>
            <span v-if="partialData">Statistics cover only the first rows of a large table</span>
            <span v-if="answer.pages > 1">Only the first of {{ answer.pages }} pages was used</span>
        </footer>
    </article>
</template>

<style lang="scss" scoped>
.plot-answer {
    padding: 1rem 0;
    border-top: 1px solid var(--color-grey-200);

    &:first-of-type {
        border-top: none;
        padding-top: 0;
    }

    p,
    li {
        line-height: 1.5;
        overflow-wrap: anywhere;
    }

    ul {
        padding-inline-start: 1.25rem;
        margin-bottom: 0.75rem;
    }

    li {
        margin-bottom: 0.375rem;
    }

    h4 {
        font-size: 0.875rem;
        font-weight: 600;
        margin: 1rem 0 0.375rem;
    }
}

.question {
    font-weight: 600;
    margin-bottom: 0.5rem;
}

.plot-type {
    font-size: 1.125rem;
    font-weight: 600;
    margin-bottom: 0.25rem;

    &::first-letter {
        text-transform: uppercase;
    }
}

.evidence {
    display: inline-block;
    padding: 0 0.375rem;
    border-radius: 0.25rem;
    font-size: 0.75rem;
    white-space: nowrap;
    color: var(--color-grey-700);
    background-color: var(--color-grey-200);

    &.evidence-table,
    &.evidence-both {
        color: var(--color-green-800);
        background-color: var(--color-green-200);
    }
}

.concerns h4 {
    color: var(--color-yellow-700);
}

.basis {
    display: flex;
    flex-direction: column;
    gap: 0.125rem;
    font-size: 0.75rem;
    color: var(--color-grey-600);
    overflow-wrap: anywhere;

    .confidence {
        font-weight: 600;
    }
}
</style>
