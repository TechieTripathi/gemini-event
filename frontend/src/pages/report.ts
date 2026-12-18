import { api, urls } from "../api";
import type { Procedure, Session } from "../types";
import { STATUS_LABEL, clear, errorText, fmtDate, fmtDuration, fmtTokens, h } from "../ui";

export function reportPage(root: HTMLElement, sessionId: string) {
  let alive = true;
  const page = h("div", { class: "page report" }, h("p", { class: "muted" }, "Loading report…"));
  root.append(page);

  function tile(label: string, value: string, sub = "") {
    return h("div", { class: "tile" }, h("div", { class: "tile-value" }, value), h("div", { class: "tile-label" }, label), sub ? h("div", { class: "tile-sub" }, sub) : null);
  }

  function render(s: Session, p: Procedure | null) {
    const sum = s.summary;
    const stepById = new Map((p?.steps ?? []).map((x) => [x.id, x]));
    const indexOf = new Map(s.steps.map((x, i) => [x.step_id, i + 1]));
    const json = URL.createObjectURL(new Blob([JSON.stringify(s, null, 2)], { type: "application/json" }));
    const transcript = s.events.filter((e) => e.type === "coach_said" || e.type === "operator_said");

    clear(
      page,
      h("a", { href: "#/", class: "back no-print" }, "← Procedures"),
      h(
        "header",
        { class: "report-head" },
        h(
          "div",
          {},
          h("div", { class: "eyebrow" }, "Session report"),
          h("h1", {}, s.procedure_title),
          h(
            "p",
            { class: "muted" },
            [s.operator ? `Operator: ${s.operator}` : "Operator: not given", fmtDate(s.started_at), s.status === "active" ? "In progress" : sum.completed ? "Completed" : "Ended early"].join(" · "),
          ),
        ),
        h(
          "div",
          { class: "row no-print" },
          h("button", { class: "btn", onclick: () => window.print() }, "Print / save PDF"),
          h("a", { class: "btn", href: json, download: `shadow-session-${s.id}.json` }, "Download JSON"),
          h("a", { class: "btn btn-primary", href: `#/coach/${s.procedure_id}` }, "Coach again"),
        ),
      ),
      h(
        "section",
        { class: "tiles" },
        tile("Total time", fmtDuration(sum.total_seconds)),
        tile("Steps done", `${sum.steps_done}/${sum.steps_total}`, sum.steps_skipped ? `${sum.steps_skipped} skipped` : ""),
        tile("First time right", sum.first_time_right_pct === null ? "–" : `${sum.first_time_right_pct}%`, "steps done with no mistakes"),
        tile("Mistakes caught", String(sum.mistakes_caught), `${sum.mistakes_resolved} fixed during the session`),
        tile("Visual checks", String(sum.checks), sum.check_latency_ms_median ? `median ${(sum.check_latency_ms_median / 1000).toFixed(1)} s` : ""),
        sum.tokens?.total
          ? tile("Gemini tokens", fmtTokens(sum.tokens.total), `coach ${fmtTokens(sum.tokens.coach.total)} · checker ${fmtTokens(sum.tokens.checker.total)}`)
          : tile("Gemini tokens", "–", "not recorded for this session"),
      ),
      h("h2", {}, "Steps"),
      h(
        "table",
        { class: "table steps-table" },
        h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Step"), h("th", {}, "Result"), h("th", {}, "Time"), h("th", {}, "Mistakes"), h("th", {}, "Evidence"))),
        h(
          "tbody",
          {},
          s.steps.map((st, i) =>
            h(
              "tr",
              {},
              h("td", { class: "num" }, String(i + 1)),
              h("td", {}, st.title, st.critical ? h("span", { class: "chip chip-crit" }, "Critical") : null, st.completion_reason ? h("div", { class: "muted small" }, st.completion_reason) : null),
              h("td", {}, h("span", { class: `chip st-chip-${st.status}` }, STATUS_LABEL[st.status])),
              h("td", { class: "num" }, fmtDuration(sum.step_seconds[st.step_id])),
              h("td", { class: "num" }, String(st.deviation_count || "")),
              h(
                "td",
                {},
                st.evidence_frame
                  ? h("a", { href: urls.sessionFrame(s.id, st.evidence_frame), target: "_blank" }, h("img", { class: "evidence", src: urls.sessionFrame(s.id, st.evidence_frame), alt: `Evidence for ${st.title}`, loading: "lazy" }))
                  : null,
              ),
            ),
          ),
        ),
      ),
      h("h2", {}, `Mistakes caught (${s.deviations.length})`),
      s.deviations.length
        ? h(
            "div",
            { class: "dev-list" },
            s.deviations.map((d) => {
              const ref = p && stepById.get(d.step_id)?.has_frame ? urls.frame(p, d.step_id) : null;
              return h(
                "article",
                { class: `dev dev-${d.severity}` },
                h(
                  "div",
                  { class: "dev-imgs" },
                  d.frame
                    ? h("figure", {}, h("img", { src: urls.sessionFrame(s.id, d.frame), alt: "Operator's work at the time" }), h("figcaption", {}, "Operator"))
                    : h("div", { class: "dev-noimg" }, "No picture"),
                  ref ? h("figure", {}, h("img", { src: ref, alt: "Expert reference" }), h("figcaption", {}, "Expert")) : null,
                ),
                h(
                  "div",
                  { class: "dev-body" },
                  h("div", { class: "muted small" }, `Step ${indexOf.get(d.step_id) ?? "?"} · ${fmtDuration(d.at - s.started_at)} into the session · found by ${d.source === "checker" ? "visual checker" : "coach"}${d.confidence !== null ? ` (${Math.round(d.confidence * 100)}%)` : ""}`),
                  h("h3", {}, d.description),
                  d.suggested_fix ? h("p", {}, h("strong", {}, "Fix: "), d.suggested_fix) : null,
                  h("p", { class: d.resolved_at ? "ok" : "bad" }, d.resolved_at ? `Fixed after ${fmtDuration(d.resolved_at - d.at)}` : "Not confirmed fixed"),
                ),
              );
            }),
          )
        : h("p", { class: "muted" }, "No mistakes were caught in this session."),
      transcript.length
        ? h(
            "details",
            { class: "transcript" },
            h("summary", {}, `Conversation (${transcript.length} lines)`),
            transcript.map((e) => h("p", {}, h("span", { class: "muted small" }, fmtDuration(e.at - s.started_at)), " ", h("b", {}, e.type === "coach_said" ? "Coach: " : "Operator: "), e.detail)),
          )
        : null,
    );
  }

  (async () => {
    try {
      const s = await api.getSession(sessionId);
      const p = await api.getProcedure(s.procedure_id).catch(() => null);
      if (alive) render(s, p);
    } catch (e) {
      clear(page, h("a", { href: "#/", class: "back" }, "← Procedures"), h("div", { class: "notice notice-bad" }, errorText(e)));
    }
  })();

  return () => {
    alive = false;
  };
}
