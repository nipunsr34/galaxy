import { storeToRefs } from "pinia";
import { ref, watch } from "vue";

import { GalaxyApi } from "@/api";
import { useConfig } from "@/composables/config";
import { useUserStore } from "@/stores/userStore";

let request: Promise<string[]> | null = null;

async function fetchAgentTypes(): Promise<string[]> {
    try {
        const { data } = await GalaxyApi().GET("/api/ai/agents");
        if (data) {
            return data.agents.map((agent) => agent.agent_type);
        }
    } catch (e) {
        console.debug("Could not list AI agents", e);
    }
    // Allow another attempt the next time an agent is needed
    request = null;
    return [];
}

/** For tests: forget which agents the server offers. */
export function resetAvailableAgents() {
    request = null;
}

/**
 * Whether the server offers an AI agent to the current user. The list is requested once per page load,
 * and only if `needed` is true.
 */
export function useAgentAvailable(agentType: string, needed: () => boolean) {
    const { config, isConfigLoaded } = useConfig();
    const { isAnonymous } = storeToRefs(useUserStore());
    const isAvailable = ref(false);

    watch(
        () => needed() && isConfigLoaded.value && Boolean(config.value?.llm_api_configured) && !isAnonymous.value,
        async (shouldAsk) => {
            if (!shouldAsk) {
                isAvailable.value = false;
                return;
            }
            request ??= fetchAgentTypes();
            isAvailable.value = (await request).includes(agentType);
        },
        { immediate: true },
    );

    return { isAvailable };
}
