import { api, urls } from "../api";
import type { CommonMistake, Procedure, Step } from "../types";
import { clear, errorText, fmtTokens, h, toJpeg, toast } from "../ui";

type DraftStep = Omit<Step, "id" | "has_frame"> & { id: string | null; has_frame: boolean };

function secondsToTs(s: number) {
  const t = Math.max(0, Math.round(s));
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

function tsToSeconds(ts: string) {
  const parts = ts.split(":").map(Number);
  if (parts.some((n) => isNaN(n))) return 0;
  return parts.reduce((acc, n) => acc * 60 + n, 0);
}

function mistakesToText(ms: CommonMistake[]) {
  return ms.map((m) => [m.mistake, m.how_it_looks, m.fix].join(" | ")).join("\n");
}

function textToMistakes(text: string): CommonMistake[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => {
      const [mistake = "", how_it_looks = "", fix = ""] = l.split("|").map((x) => x.trim());
      return { mistake, how_it_looks, fix };
    });
}

export function editorPage(root: HTMLElement, procedureId: string) {
  let alive = true;
  let pollTimer: number | undefined;
  let proc: Procedure | null = null;
  let draft: DraftStep[] = [];
  let dirty = false;

  const page = h("div", { class: "page" });
  root.append(page);

  const markDirty = () => {
    dirty = true;
    saveBtn.disabled = false;
    saveBtn.textContent = "Save changes";
  };

  const titleInput = h("input", { type: "text", class: "title-input", maxlength: 120, oninput: markDirty });
  const stationInput = h("input", { type: "text", placeholder: "Station / product", oninput: markDirty });
  const saveBtn = h("button", { class: "btn btn-primary", disabled: true }, "Saved");
  const coachBtn = h("button", { class: "btn" }, "Start coaching →");
  const stepsBox = h("div", { class: "steps-edit" });
  const video = h("video", { controls: true, playsinline: true, preload: "metadata", class: "expert-video" });

  async function save(): Promise<boolean> {
    if (!proc) return false;
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      proc = await api.updateProcedure(proc.id, {
        title: titleInput.value.trim() || proc.title,
        station: stationInput.value.trim(),
        tools: proc.tools,
        parts: proc.parts,
        steps: draft.map(({ has_frame: _h, ...s }) => s),
      });
      dirty = false;
      saveBtn.textContent = "Saved";
      render();
      return true;
    } catch (e) {
      toast(errorText(e), "error");
      saveBtn.disabled = false;
      saveBtn.textContent = "Save changes";
      return false;
    }
  }
  saveBtn.addEventListener("click", () => void save());
  coachBtn.addEventListener("click", async () => {
    if (dirty && !(await save())) return;
    location.hash = `#/coach/${procedureId}`;
  });

  function field(label: string, input: HTMLElement, hint?: string) {
    return h("label", { class: "field" }, h("span", { class: "field-label" }, label), input, hint ? h("span", { class: "hint" }, hint) : null);
  }

  function textarea(value: string, rows: number, onChange: (v: string) => void, placeholder = "") {
    return h("textarea", {
      rows,
      value,
      placeholder,
      oninput: (e: Event) => {
        onChange((e.target as HTMLTextAreaElement).value);
        markDirty();
      },
    });
  }

  function stepCard(s: DraftStep, i: number) {
    const p = proc!;
    const frame =
      s.id && s.has_frame
        ? h("img", { src: urls.frame(p, s.id), alt: `Reference for ${s.title}`, class: "ref-thumb" })
        : h("div", { class: "ref-thumb ref-empty" }, "No reference picture");

    const imgInput = h("input", { type: "file", accept: "image/*", class: "visually-hidden" });
    imgInput.addEventListener("change", async () => {
      const f = imgInput.files?.[0];
      if (!f || !s.id) return;
      try {
        proc = await api.uploadFrame(p.id, s.id, await toJpeg(f));
        s.has_frame = true;
        toast("Reference picture saved.");
        render();
      } catch (e) {
        toast(errorText(e), "error");
      }
    });

    const tsInput = (key: "start_ts" | "end_ts" | "key_frame_ts") =>
      h("input", {
        type: "text",
        value: s[key],
        class: "ts",
        pattern: "[0-9:.]+",
        oninput: (e: Event) => {
          s[key] = (e.target as HTMLInputElement).value;
          markDirty();
        },
      });

    const move = (d: number) => {
      const j = i + d;
      if (j < 0 || j >= draft.length) return;
      [draft[i], draft[j]] = [draft[j], draft[i]];
      markDirty();
      renderSteps();
    };

    const keyInput = tsInput("key_frame_ts");
    const hasVideo = !!p.video_file;

    return h(
      "article",
      { class: `step-edit ${s.critical ? "is-critical" : ""}` },
      h(
        "div",
        { class: "step-edit-side" },
        h("div", { class: "step-num" }, String(i + 1).padStart(2, "0")),
        frame,
        s.id
          ? h("button", { class: "btn btn-small", onclick: () => imgInput.click() }, s.has_frame ? "Replace picture" : "Upload picture")
          : h("span", { class: "hint" }, "Save first to add a picture"),
        imgInput,
        hasVideo
          ? h(
              "div",
              { class: "ts-row" },
              h("span", { class: "hint" }, "Key frame"),
              keyInput,
              h(
                "button",
                {
                  class: "btn btn-small",
                  title: "Use the video's current time as the key frame",
                  onclick: () => {
                    keyInput.value = secondsToTs(video.currentTime);
                    s.key_frame_ts = keyInput.value;
                    markDirty();
                  },
                },
                "Use current time",
              ),
            )
          : null,
        hasVideo
          ? h(
              "button",
              {
                class: "btn btn-small btn-ghost",
                onclick: () => {
                  video.currentTime = tsToSeconds(s.start_ts);
                  void video.play();
                },
              },
              `▶ Play from ${s.start_ts}`,
            )
          : null,
      ),
      h(
        "div",
        { class: "step-edit-main" },
        h(
          "div",
          { class: "row" },
          h("input", {
            type: "text",
            class: "step-title",
            value: s.title,
            "aria-label": "Step title",
            oninput: (e: Event) => {
              s.title = (e.target as HTMLInputElement).value;
              markDirty();
            },
          }),
          h(
            "label",
            { class: "critical-toggle" },
            h("input", {
              type: "checkbox",
              checked: s.critical,
              onchange: (e: Event) => {
                s.critical = (e.target as HTMLInputElement).checked;
                markDirty();
                renderSteps();
              },
            }),
            " Critical",
          ),
          h("button", { class: "icon-btn", title: "Move up", "aria-label": "Move up", onclick: () => move(-1) }, "↑"),
          h("button", { class: "icon-btn", title: "Move down", "aria-label": "Move down", onclick: () => move(1) }, "↓"),
          h(
            "button",
            {
              class: "icon-btn danger",
              title: "Delete step",
              "aria-label": "Delete step",
              onclick: () => {
                draft.splice(i, 1);
                markDirty();
                renderSteps();
              },
            },
            "✕",
          ),
        ),
        field("Instruction (spoken to the operator)", textarea(s.instruction, 2, (v) => (s.instruction = v))),
        field("What the camera should see when done", textarea(s.expected_end_state, 2, (v) => (s.expected_end_state = v))),
        h(
          "div",
          { class: "two-col" },
          field(
            "Visual checks",
            textarea(s.visual_checks.join("\n"), 4, (v) => (s.visual_checks = v.split("\n").map((x) => x.trim()).filter(Boolean))),
            "One per line. Things a camera can see.",
          ),
          field(
            "Common mistakes",
            textarea(mistakesToText(s.common_mistakes), 4, (v) => (s.common_mistakes = textToMistakes(v)), "Mistake | how it looks | fix"),
            "One per line: mistake | how it looks | fix",
          ),
        ),
      ),
    );
  }

  function renderSteps() {
    clear(
      stepsBox,
      draft.map(stepCard),
      h(
        "button",
        {
          class: "btn add-step",
          onclick: () => {
            draft.push({
              id: null,
              has_frame: false,
              title: "New step",
              instruction: "",
              expected_end_state: "",
              visual_checks: [],
              common_mistakes: [],
              critical: false,
              start_ts: "00:00",
              end_ts: "00:00",
              key_frame_ts: video.currentTime ? secondsToTs(video.currentTime) : "00:00",
            });
            markDirty();
            renderSteps();
          },
        },
        "+ Add step",
      ),
    );
  }

  function render() {
    const p = proc!;
    if (p.status === "processing") {
      clear(
        page,
        h("a", { href: "#/", class: "back" }, "← Procedures"),
        h(
          "div",
          { class: "card processing" },
          h("div", { class: "spinner", "aria-hidden": true }),
          h("h1", {}, "Gemini is watching the expert video…"),
          h("p", { class: "muted" }, "It pulls out each step, what it should look like, and the mistakes to watch for. This usually takes under two minutes."),
        ),
      );
      pollTimer = window.setTimeout(load, 3000);
      return;
    }
    if (p.status === "error") {
      clear(
        page,
        h("a", { href: "#/", class: "back" }, "← Procedures"),
        h(
          "div",
          { class: "card" },
          h("h1", {}, "Couldn't build this procedure"),
          h("p", { class: "notice notice-bad" }, p.error ?? "Unknown error."),
          h(
            "button",
            {
              class: "btn",
              onclick: async () => {
                await api.deleteProcedure(p.id);
                location.hash = "#/";
              },
            },
            "Delete and try another video",
          ),
        ),
      );
      return;
    }

    titleInput.value = p.title;
    stationInput.value = p.station;
    draft = p.steps.map((s) => ({ ...s, visual_checks: [...s.visual_checks], common_mistakes: s.common_mistakes.map((m) => ({ ...m })) }));
    if (p.video_file && !video.src) video.src = urls.video(p);

    clear(
      page,
      h("a", { href: "#/", class: "back" }, "← Procedures"),
      h(
        "div",
        { class: "editor-head" },
        h("div", { class: "grow" }, titleInput, stationInput),
        h("div", { class: "row" }, saveBtn, coachBtn),
      ),
      h(
        "p",
        { class: "muted small" },
        "Check each step before coaching: the coach and the checker follow exactly what is written here. Mark steps as critical when a mistake causes a defect or hazard: those can't be skipped and need the camera to confirm them.",
      ),
      p.tokens_capture
        ? h(
            "p",
            {
              class: "muted small",
              title: `${p.tokens_capture.input.toLocaleString()} in, ${p.tokens_capture.output.toLocaleString()} out (output includes thinking)`,
            },
            `Gemini used ${fmtTokens(p.tokens_capture.input + p.tokens_capture.output)} tokens to turn the video into these steps.`,
          )
        : null,
      h(
        "div",
        { class: p.video_file ? "editor-grid" : "" },
        stepsBox,
        p.video_file
          ? h(
              "aside",
              { class: "editor-aside" },
              video,
              p.tools.length ? h("div", {}, h("h3", {}, "Tools"), h("ul", {}, p.tools.map((t) => h("li", {}, t)))) : null,
              p.parts.length
                ? h("div", {}, h("h3", {}, "Parts"), h("ul", {}, p.parts.map((x) => h("li", {}, h("strong", {}, x.name), ` · ${x.identifying_features}`))))
                : null,
            )
          : null,
      ),
    );
    renderSteps();
  }

  async function load() {
    try {
      const p = await api.getProcedure(procedureId);
      if (!alive) return;
      proc = p;
      render();
    } catch (e) {
      clear(page, h("a", { href: "#/", class: "back" }, "← Procedures"), h("div", { class: "notice notice-bad" }, errorText(e)));
    }
  }
  void load();

  const beforeUnload = (e: BeforeUnloadEvent) => {
    if (dirty) e.preventDefault();
  };
  window.addEventListener("beforeunload", beforeUnload);

  return () => {
    alive = false;
    clearTimeout(pollTimer);
    window.removeEventListener("beforeunload", beforeUnload);
    video.pause();
  };
}
