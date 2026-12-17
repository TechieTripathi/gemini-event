import { api, urls } from "../api";
import type { Procedure, SessionListItem } from "../types";
import { clear, errorText, fmtDate, fmtDuration, h, toast } from "../ui";

export function libraryPage(root: HTMLElement) {
  let alive = true;
  let pollTimer: number | undefined;

  const healthBox = h("div");
  const procGrid = h("div", { class: "proc-grid" }, h("p", { class: "muted" }, "Loading…"));
  const sessionsBox = h("div");

  // -- upload card -----------------------------------------------------------
  const fileInput = h("input", { type: "file", accept: "video/*", id: "video-file", class: "visually-hidden" });
  const titleInput = h("input", { type: "text", placeholder: "Title (optional, Gemini will suggest one)", maxlength: 120 });
  const fileLabel = h("span", { class: "file-name" }, "No video chosen");
  const progress = h("div", { class: "progress", hidden: true }, h("div", { class: "bar" }));
  const uploadBtn = h("button", { class: "btn btn-primary", disabled: true }, "Upload and extract steps");
  const drop = h(
    "label",
    { class: "drop", for: "video-file" },
    h("strong", {}, "Choose the expert video"),
    h("span", { class: "muted" }, "or drop it here · mp4, mov, webm · film the whole task once, top-down"),
    fileLabel,
  );

  const pick = (f: File | undefined) => {
    if (!f) return;
    const dt = new DataTransfer();
    dt.items.add(f);
    fileInput.files = dt.files;
    fileLabel.textContent = `${f.name} · ${(f.size / 1e6).toFixed(1)} MB`;
    uploadBtn.disabled = false;
  };
  fileInput.addEventListener("change", () => pick(fileInput.files?.[0]));
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    pick(e.dataTransfer?.files?.[0]);
  });

  uploadBtn.addEventListener("click", async () => {
    const f = fileInput.files?.[0];
    if (!f) return;
    uploadBtn.disabled = true;
    progress.hidden = false;
    const bar = progress.firstElementChild as HTMLElement;
    try {
      const p = await api.uploadProcedure(f, titleInput.value, (x) => (bar.style.width = `${Math.round(x * 100)}%`));
      location.hash = `#/procedures/${p.id}`;
    } catch (e) {
      toast(errorText(e), "error");
      uploadBtn.disabled = false;
      progress.hidden = true;
    }
  });

  const demoBtn = h(
    "button",
    {
      class: "btn",
      onclick: async () => {
        try {
          const p = await api.createDemo();
          toast("Demo procedure added. Add reference pictures in the editor for better checking.");
          location.hash = `#/procedures/${p.id}`;
        } catch (e) {
          toast(errorText(e), "error");
        }
      },
    },
    "Add the terminal-block demo procedure",
  );

  root.append(
    h(
      "div",
      { class: "page" },
      h(
        "header",
        { class: "hero" },
        h("div", { class: "brand" }, h("span", { class: "logo", "aria-hidden": true }), "Shadow"),
        h("h1", {}, "Record your best technician once.", h("br"), "Coach every new operator live."),
        h(
          "p",
          { class: "lede" },
          "Upload one video of the task done right. Gemini turns it into checked steps. Then a live voice coach watches each new operator through the camera, catches mistakes during the step, and keeps evidence for every session.",
        ),
      ),
      healthBox,
      h(
        "section",
        { class: "card upload" },
        h("h2", {}, "New procedure from video"),
        fileInput,
        drop,
        h("div", { class: "row" }, titleInput, uploadBtn),
        progress,
        h("div", { class: "row muted small" }, "No video yet?", demoBtn),
      ),
      h("section", {}, h("h2", {}, "Procedures"), procGrid),
      h("section", {}, h("h2", {}, "Recent sessions"), sessionsBox),
    ),
  );

  // -- data ------------------------------------------------------------------
  function procCard(p: Procedure) {
    const thumbStep = p.steps.find((s) => s.has_frame);
    const thumb = thumbStep
      ? h("img", { src: urls.frame(p, thumbStep.id), alt: "", loading: "lazy" })
      : h("div", { class: "thumb-empty" }, p.status === "processing" ? "Extracting steps…" : "No pictures yet");
    const status =
      p.status === "processing"
        ? h("span", { class: "chip chip-busy" }, "Processing")
        : p.status === "error"
          ? h("span", { class: "chip chip-bad" }, "Error")
          : h("span", { class: "chip" }, `${p.steps.length} steps`);
    return h(
      "article",
      { class: "proc-card" },
      h("a", { href: `#/procedures/${p.id}`, class: "thumb" }, thumb),
      h(
        "div",
        { class: "proc-body" },
        h("h3", {}, h("a", { href: `#/procedures/${p.id}` }, p.title)),
        h("div", { class: "muted small" }, p.station || (p.source === "video" ? "From video" : "Written by hand")),
        h(
          "div",
          { class: "row" },
          status,
          h("span", { class: "spacer" }),
          h("a", { class: "btn btn-small", href: `#/procedures/${p.id}` }, "Edit"),
          p.status === "ready" && p.steps.length
            ? h("a", { class: "btn btn-small btn-primary", href: `#/coach/${p.id}` }, "Coach")
            : null,
        ),
      ),
    );
  }

  function sessionsTable(list: SessionListItem[]) {
    if (!list.length) return h("p", { class: "muted" }, "No sessions yet. Open a procedure and press Coach.");
    return h(
      "table",
      { class: "table" },
      h(
        "thead",
        {},
        h("tr", {}, h("th", {}, "When"), h("th", {}, "Procedure"), h("th", {}, "Operator"), h("th", {}, "Steps"), h("th", {}, "Mistakes caught"), h("th", {}, "Time"), h("th", {})),
      ),
      h(
        "tbody",
        {},
        list.slice(0, 15).map((s) =>
          h(
            "tr",
            {},
            h("td", {}, fmtDate(s.started_at)),
            h("td", {}, s.procedure_title),
            h("td", {}, s.operator || "–"),
            h("td", {}, `${s.summary.steps_done}/${s.summary.steps_total}`),
            h("td", {}, String(s.summary.mistakes_caught)),
            h("td", {}, fmtDuration(s.summary.total_seconds)),
            h("td", {}, h("a", { href: `#/sessions/${s.id}` }, s.status === "active" ? "Open" : "Report")),
          ),
        ),
      ),
    );
  }

  async function load() {
    try {
      const [health, procs, sessions] = await Promise.all([api.health(), api.listProcedures(), api.listSessions()]);
      if (!alive) return;
      clear(
        healthBox,
        health.api_key_set
          ? null
          : h("div", { class: "notice notice-bad" }, "GEMINI_API_KEY is not set on the server. Add it to the .env file and restart the backend."),
      );
      clear(procGrid, procs.length ? procs.map(procCard) : h("p", { class: "muted" }, "No procedures yet. Upload an expert video or add the demo."));
      clear(sessionsBox, sessionsTable(sessions));
      if (procs.some((p) => p.status === "processing")) pollTimer = window.setTimeout(load, 3000);
    } catch (e) {
      clear(procGrid, h("div", { class: "notice notice-bad" }, `Can't reach the backend: ${errorText(e)}. Is it running (port 8787)?`));
    }
  }
  void load();

  return () => {
    alive = false;
    clearTimeout(pollTimer);
  };
}
