// Helpers for the exam request (the body of POST /v1/generations, camelCase).

export type Req = Record<string, any>;

export const EXAM_TYPES = ["Quiz", "Midterm", "Final"] as const;

export interface Sources {
  useLectures: boolean;
  useBanks: boolean;
  usePastExams: boolean;
  questionSetIds: string[];
}

export function blankRequest(courseId: string): Req {
  return {
    courseId,
    examTitle: "",
    examType: "Quiz",
    durationMinutes: 30,
    totalMarks: 10,
    units: [],
    instructions: "",
    sources: { useLectures: true, useBanks: true, usePastExams: true, questionSetIds: [] },
    reuseMode: "NewOnly",
  };
}

/** A deep copy with the defaults the contract would fill in, so the form can show every field. */
export function editable(request: Req): Req {
  const copy: Req = JSON.parse(JSON.stringify(request));
  copy.examTitle = copy.examTitle ?? "";
  copy.units = copy.units ?? [];
  copy.instructions = copy.instructions ?? "";
  copy.reuseMode = copy.reuseMode ?? "NewOnly";
  copy.sources = { useLectures: true, useBanks: true, usePastExams: true, questionSetIds: [], ...(copy.sources ?? {}) };
  return copy;
}

/** The body actually sent: empty optional fields are left out. */
export function wireRequest(request: Req): Req {
  const body: Req = { ...request };
  if (!body.examTitle) delete body.examTitle;
  if (!body.problemCount) delete body.problemCount;
  if (!body.questionMix) delete body.questionMix;
  return body;
}

export function sourcesOf(request: Req): Sources {
  return { useLectures: true, useBanks: true, usePastExams: true, questionSetIds: [], ...(request.sources ?? {}) };
}

export function mixText(mix: Req | null | undefined): string | null {
  if (!mix) return null;
  const parts = [
    mix.mcq ? `${mix.mcq} MCQ` : "",
    mix.trueFalse ? `${mix.trueFalse} true/false` : "",
    mix.freeForm ? `${mix.freeForm} free-form` : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

export function sourcesText(request: Req): string {
  const s = sourcesOf(request);
  const parts = [s.useLectures && "lectures", s.useBanks && "question bank", s.usePastExams && "past exams"].filter(Boolean);
  if (!parts.length) return "no course material";
  const sets = s.questionSetIds.length ? ` (${s.questionSetIds.join(", ")})` : "";
  return parts.join(", ") + sets;
}

/** Short facts about a request, for chips. */
export function specChips(request: Req): string[] {
  return [
    request.examType,
    `${request.durationMinutes} min`,
    `${request.totalMarks} marks`,
    request.problemCount ? `${request.problemCount} problem${request.problemCount > 1 ? "s" : ""}` : "",
    mixText(request.questionMix) ?? "",
  ].filter(Boolean);
}
