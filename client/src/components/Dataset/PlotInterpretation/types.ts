import type { components } from "@/api";

export type PlotLanguage = components["schemas"]["PlotInterpretationLanguage"];
export type Evidence = "image" | "table" | "both";
export type Confidence = components["schemas"]["ConfidenceLevel"];

/** Structured explanation the plot interpretation agent returns in its response metadata. */
export interface PlotInterpretation {
    answer: string;
    plot_type: string;
    summary: string;
    findings: { statement: string; basis: Evidence }[];
    quality_concerns: string[];
    cannot_conclude: string[];
    confidence: Confidence;
}

export interface PlotDataSource {
    name: string;
    rows: number;
    complete: boolean;
}

export interface PlotAnswer {
    query: string;
    /** Whole answer as markdown, for copying */
    content: string;
    interpretation: PlotInterpretation;
    dataSources: PlotDataSource[];
    pages: number;
}

/** Languages with their own names, so readers can find theirs. Values match the API. */
export const PLOT_LANGUAGES: { value: PlotLanguage; label: string }[] = [
    { value: "English", label: "English" },
    { value: "Assamese", label: "অসমীয়া (Assamese)" },
    { value: "Bengali", label: "বাংলা (Bengali)" },
    { value: "Gujarati", label: "ગુજરાતી (Gujarati)" },
    { value: "Hindi", label: "हिन्दी (Hindi)" },
    { value: "Kannada", label: "ಕನ್ನಡ (Kannada)" },
    { value: "Malayalam", label: "മലയാളം (Malayalam)" },
    { value: "Marathi", label: "मराठी (Marathi)" },
    { value: "Odia", label: "ଓଡ଼ିଆ (Odia)" },
    { value: "Punjabi", label: "ਪੰਜਾਬੀ (Punjabi)" },
    { value: "Tamil", label: "தமிழ் (Tamil)" },
    { value: "Telugu", label: "తెలుగు (Telugu)" },
    { value: "Urdu", label: "اردو (Urdu)" },
];

/** Dataset formats the agent can read. */
export const INTERPRETABLE_FORMATS = ["png", "jpg", "gif", "pdf"];
