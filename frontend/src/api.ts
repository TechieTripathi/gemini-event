import type {
  CheckResult,
  Deviation,
  Health,
  LiveToken,
  Procedure,
  Session,
  SessionListItem,
  StepResult,
  TokenSummary,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    /* not JSON */
  }
  if (!res.ok) {
    const detail = data?.detail;
    const msg = typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : text || res.statusText;
    throw new ApiError(res.status, msg);
  }
  return data as T;
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  return parse<T>(res);
}

async function form<T>(path: string, fd: FormData): Promise<T> {
  return parse<T>(await fetch(path, { method: "POST", body: fd }));
}

export const api = {
  health: () => json<Health>("GET", "/api/health"),

  listProcedures: () => json<Procedure[]>("GET", "/api/procedures"),
  getProcedure: (id: string) => json<Procedure>("GET", `/api/procedures/${id}`),
  createDemo: () => json<Procedure>("POST", "/api/procedures/demo"),
  updateProcedure: (id: string, body: unknown) => json<Procedure>("PUT", `/api/procedures/${id}`, body),
  deleteProcedure: (id: string) => json<void>("DELETE", `/api/procedures/${id}`),

  uploadProcedure(file: File, title: string, onProgress: (fraction: number) => void): Promise<Procedure> {
    // XHR instead of fetch so we can show upload progress for large videos.
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/procedures");
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => {
        let data: any = null;
        try {
          data = JSON.parse(xhr.responseText);
        } catch {
          /* ignore */
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new ApiError(xhr.status, data?.detail ?? xhr.statusText));
      };
      xhr.onerror = () => reject(new ApiError(0, "Upload failed: network error."));
      const fd = new FormData();
      fd.append("video", file);
      fd.append("title", title);
      xhr.send(fd);
    });
  },

  uploadFrame(procedureId: string, stepId: string, jpeg: Blob) {
    const fd = new FormData();
    fd.append("image", jpeg, "reference.jpg");
    return form<Procedure>(`/api/procedures/${procedureId}/frames/${stepId}`, fd);
  },

  listSessions: () => json<SessionListItem[]>("GET", "/api/sessions"),
  createSession: (procedure_id: string, operator: string) =>
    json<Session>("POST", "/api/sessions", { procedure_id, operator }),
  getSession: (id: string) => json<Session>("GET", `/api/sessions/${id}`),
  liveToken: (id: string, resume_handle: string | null) =>
    json<LiveToken>("POST", `/api/sessions/${id}/live-token`, { resume_handle }),

  check(sessionId: string, frame: Blob) {
    const fd = new FormData();
    fd.append("frame", frame, "frame.jpg");
    return form<CheckResult>(`/api/sessions/${sessionId}/check`, fd);
  },

  complete(sessionId: string, stepId: string, frame: Blob | null, note: string) {
    const fd = new FormData();
    if (frame) fd.append("frame", frame, "frame.jpg");
    fd.append("note", note);
    return form<StepResult>(`/api/sessions/${sessionId}/steps/${encodeURIComponent(stepId)}/complete`, fd);
  },

  skip: (sessionId: string, stepId: string, reason: string) =>
    json<StepResult>("POST", `/api/sessions/${sessionId}/steps/${encodeURIComponent(stepId)}/skip`, { reason }),

  deviation(sessionId: string, stepId: string, description: string, severity: string, frame: Blob | null) {
    const fd = new FormData();
    fd.append("step_id", stepId);
    fd.append("description", description);
    fd.append("severity", severity);
    if (frame) fd.append("frame", frame, "frame.jpg");
    return form<Deviation>(`/api/sessions/${sessionId}/deviations`, fd);
  },

  usage: (sessionId: string, input: number, output: number) =>
    json<TokenSummary>("POST", `/api/sessions/${sessionId}/usage`, { input, output }),

  event: (sessionId: string, type: string, detail: string, step_id: string | null = null) =>
    json<void>("POST", `/api/sessions/${sessionId}/events`, { type, detail, step_id }),

  finish: (sessionId: string) => json<Session>("POST", `/api/sessions/${sessionId}/finish`),
};

export const urls = {
  frame: (p: Procedure, stepId: string) => `/api/procedures/${p.id}/frames/${stepId}.jpg?v=${p.updated_at}`,
  video: (p: Procedure) => `/api/procedures/${p.id}/video`,
  sessionFrame: (sessionId: string, name: string) => `/api/sessions/${sessionId}/frames/${encodeURIComponent(name)}`,
};
