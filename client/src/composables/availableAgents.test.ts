import { createTestingPinia } from "@pinia/testing";
import { getFakeRegisteredUser } from "@tests/test-data";
import flushPromises from "flush-promises";
import { setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { effectScope, ref } from "vue";

import { HttpResponse, useServerMock } from "@/api/client/__mocks__";
import { useUserStore } from "@/stores/userStore";

import { resetAvailableAgents, useAgentAvailable } from "./availableAgents";

const config = ref<Record<string, unknown>>({ llm_api_configured: true });
vi.mock("@/composables/config", () => ({ useConfig: () => ({ config, isConfigLoaded: ref(true) }) }));

const { server, http } = useServerMock();

describe("useAgentAvailable", () => {
    let calls: number;

    beforeEach(() => {
        calls = 0;
        config.value = { llm_api_configured: true };
        resetAvailableAgents();
        setActivePinia(createTestingPinia({ createSpy: vi.fn }));
        useUserStore().currentUser = getFakeRegisteredUser();
        server.use(
            http.untyped.get("/api/ai/agents", () => {
                calls++;
                return HttpResponse.json({ agents: [{ agent_type: "plot_interpretation" }], total_count: 1 });
            }),
        );
    });

    async function available(agentType = "plot_interpretation", needed = true) {
        const scope = effectScope();
        const { isAvailable } = scope.run(() => useAgentAvailable(agentType, () => needed))!;
        await flushPromises();
        scope.stop();
        return isAvailable.value;
    }

    it("reports offered agents and asks the server once", async () => {
        expect(await available()).toBe(true);
        expect(await available("disabled_agent")).toBe(false);
        expect(calls).toBe(1);
    });

    it("does not ask unless needed, configured and logged in", async () => {
        expect(await available("plot_interpretation", false)).toBe(false);
        config.value = { llm_api_configured: false };
        expect(await available()).toBe(false);
        config.value = { llm_api_configured: true };
        useUserStore().currentUser = { isAnonymous: true, total_disk_usage: 0, nice_total_disk_usage: "0" } as never;
        expect(await available()).toBe(false);
        expect(calls).toBe(0);
    });

    it("tries again after a failure", async () => {
        server.use(http.untyped.get("/api/ai/agents", () => HttpResponse.error(), { once: true }));
        vi.spyOn(console, "debug").mockImplementation(() => {});
        expect(await available()).toBe(false);
        expect(await available()).toBe(true);
    });
});
