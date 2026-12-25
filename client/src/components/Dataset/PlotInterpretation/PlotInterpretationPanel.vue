<script setup lang="ts">
import { faCopy, faRedo, faTimes } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/vue-fontawesome";
import { computed, nextTick, onMounted, ref } from "vue";

import { GalaxyApi } from "@/api";
import { useUserLocalStorage } from "@/composables/userLocalStorage";
import { copy } from "@/utils/clipboard";
import { errorMessageAsString } from "@/utils/simple-error";

import {
    PLOT_LANGUAGES,
    type PlotAnswer,
    type PlotDataSource,
    type PlotInterpretation,
    type PlotLanguage,
} from "./types";

import PlotAnswerCard from "./PlotAnswerCard.vue";
import GButton from "@/components/BaseComponents/GButton.vue";
import LoadingSpan from "@/components/LoadingSpan.vue";

const MAX_QUESTION_LENGTH = 2000;
const MAX_ANSWER_LENGTH = 10000;
const MAX_PREVIOUS = 5;

interface Props {
    datasetId: string;
}

const props = defineProps<Props>();

const emit = defineEmits<{
    (e: "close"): void;
}>();

const language = useUserLocalStorage<PlotLanguage>("plot-interpretation-language", "English");
const answers = ref<PlotAnswer[]>([]);
const question = ref("");
const pendingQuestion = ref("");
const busy = ref(false);
const errorMessage = ref("");

const panel = ref<HTMLElement | null>(null);

// On narrow screens the panel opens below the plot, out of view
onMounted(() => panel.value?.scrollIntoView?.({ block: "nearest" }));

const started = computed(() => answers.value.length > 0);
const canAsk = computed(() => !busy.value && question.value.trim().length > 0);

async function scrollTo(selector: string, block: "start" | "nearest") {
    await nextTick();
    const matches = panel.value?.querySelectorAll(selector);
    matches?.[matches.length - 1]?.scrollIntoView?.({ block });
}

async function ask(query: string) {
    if (busy.value) {
        return;
    }
    busy.value = true;
    errorMessage.value = "";
    pendingQuestion.value = query;
    scrollTo(".pending", "nearest");

    let data;
    try {
        const result = await GalaxyApi().POST("/api/ai/agents/plot-interpretation", {
            body: {
                dataset_id: props.datasetId,
                query: query || null,
                language: language.value,
                previous: answers.value.slice(-MAX_PREVIOUS).map((answer) => ({
                    query: answer.query || "Explain this plot.",
                    answer: answer.content.slice(0, MAX_ANSWER_LENGTH),
                })),
            },
        });
        if (result.error) {
            errorMessage.value = errorMessageAsString(result.error, "The plot could not be interpreted.");
            return;
        }
        data = result.data;
    } catch {
        errorMessage.value = "Could not reach the Galaxy server. Check your connection and try again.";
        return;
    } finally {
        busy.value = false;
    }

    const interpretation = data.metadata?.interpretation as PlotInterpretation | undefined;
    if (!interpretation) {
        // The server answers with an explanation instead of an error if the AI service is unavailable
        errorMessage.value = data.content;
        return;
    }
    answers.value.push({
        query,
        content: data.content,
        interpretation,
        dataSources: (data.metadata?.data_sources as PlotDataSource[] | undefined) ?? [],
        pages: (data.metadata?.pages as number | undefined) ?? 1,
    });
    question.value = "";
    scrollTo(".plot-answer", "start");
}

function submitQuestion() {
    if (canAsk.value) {
        ask(question.value.trim());
    }
}

function startOver() {
    answers.value = [];
    errorMessage.value = "";
}

function copyAnswers() {
    const text = answers.value
        .map((answer) => (answer.query ? `**${answer.query}**\n\n${answer.content}` : answer.content))
        .join("\n\n---\n\n");
    copy(text, "Explanation copied to your clipboard");
}
</script>

<template>
    <aside
        ref="panel"
        class="plot-interpretation"
        aria-label="Plot explanation"
        data-description="plot interpretation panel">
        <header>
            <h2 v-localize>Explain this plot</h2>
            <div class="header-actions">
                <GButton
                    v-if="started"
                    size="small"
                    transparent
                    icon-only
                    title="Copy explanation"
                    data-description="copy plot explanation"
                    @click="copyAnswers">
                    <FontAwesomeIcon :icon="faCopy" fixed-width />
                </GButton>
                <GButton
                    v-if="started"
                    size="small"
                    transparent
                    icon-only
                    title="Start over"
                    :disabled="busy"
                    data-description="restart plot explanation"
                    @click="startOver">
                    <FontAwesomeIcon :icon="faRedo" fixed-width />
                </GButton>
                <GButton
                    size="small"
                    transparent
                    icon-only
                    title="Close"
                    data-description="close plot explanation"
                    @click="emit('close')">
                    <FontAwesomeIcon :icon="faTimes" fixed-width />
                </GButton>
            </div>
        </header>

        <div class="content" aria-live="polite">
            <p v-if="!started" class="disclosure" data-description="plot data notice">
                This sends the plot, the settings of the tool that made it, and statistics and sample rows from its
                input tables to the AI service this Galaxy server uses. Don't use it for data you may not share.
            </p>

            <PlotAnswerCard v-for="(answer, index) in answers" :key="index" :answer="answer" :follow-up="index > 0" />

            <div v-if="busy" class="pending" data-description="plot explanation loading">
                <p v-if="pendingQuestion" class="font-weight-bold" dir="auto">{{ pendingQuestion }}</p>
                <LoadingSpan message="Looking at the plot and its data" />
            </div>
            <div v-if="errorMessage" class="alert alert-danger" role="alert" data-description="plot explanation error">
                {{ errorMessage }}
            </div>
        </div>

        <form class="controls" @submit.prevent="submitQuestion">
            <label class="language">
                <span v-localize>Language</span>
                <select v-model="language" class="custom-select custom-select-sm" :disabled="busy">
                    <option v-for="option in PLOT_LANGUAGES" :key="option.value" :value="option.value">
                        {{ option.label }}
                    </option>
                </select>
            </label>
            <GButton
                v-if="!started"
                color="blue"
                :disabled="busy"
                data-description="explain plot button"
                @click="ask('')">
                <span v-localize>Explain plot</span>
            </GButton>
            <label class="question-label">
                <span>{{ started ? "Ask a follow-up question" : "Or ask a specific question" }}</span>
                <textarea
                    v-model="question"
                    class="form-control"
                    rows="2"
                    dir="auto"
                    :maxlength="MAX_QUESTION_LENGTH"
                    :disabled="busy"
                    placeholder="Example: How many genes are significantly upregulated?"
                    data-description="plot question"
                    @keydown.enter.exact.prevent="submitQuestion" />
            </label>
            <GButton
                :color="started ? 'blue' : 'grey'"
                :disabled="!canAsk"
                data-description="ask plot question button"
                @click="submitQuestion">
                <span v-localize>Ask</span>
            </GButton>
            <small v-if="started" class="text-muted">AI-generated. Check important findings against your data.</small>
        </form>
    </aside>
</template>

<style lang="scss" scoped>
.plot-interpretation {
    display: flex;
    flex-direction: column;
    min-height: 0;
    background-color: var(--background-color);
}

header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0.75rem 1rem;
    border-bottom: 1px solid var(--color-grey-200);

    h2 {
        font-size: 1rem;
        font-weight: 600;
        margin: 0;
    }
}

.header-actions {
    display: flex;
    gap: 0.25rem;
}

.content {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 1rem;
}

.disclosure {
    line-height: 1.5;
    margin: 0;
}

.pending {
    padding-top: 1rem;
}

.controls {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    padding: 0.75rem 1rem;
    border-top: 1px solid var(--color-grey-200);

    label {
        margin: 0;
    }

    .g-button {
        justify-content: center;
    }
}

.language {
    display: flex;
    align-items: center;
    gap: 0.5rem;

    select {
        flex: 1 1 auto;
        width: auto;
    }
}

.question-label textarea {
    margin-top: 0.25rem;
    resize: vertical;

    &::placeholder {
        color: var(--color-grey-400);
    }
}
</style>
