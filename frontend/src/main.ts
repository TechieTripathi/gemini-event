import "./styles.css";
import { coachPage } from "./pages/coach";
import { editorPage } from "./pages/editor";
import { libraryPage } from "./pages/library";
import { reportPage } from "./pages/report";

type Cleanup = (() => void) | void;

const root = document.getElementById("app")!;
let cleanup: Cleanup;

function route() {
  if (typeof cleanup === "function") cleanup();
  cleanup = undefined;
  root.replaceChildren();
  window.scrollTo(0, 0);
  const [, page, id] = (location.hash.replace(/^#\/?/, "") || "").match(/^([^/]*)\/?(.*)$/) ?? [];
  if (page === "procedures" && id) cleanup = editorPage(root, id);
  else if (page === "coach" && id) cleanup = coachPage(root, id);
  else if (page === "sessions" && id) cleanup = reportPage(root, id);
  else cleanup = libraryPage(root);
}

window.addEventListener("hashchange", route);
route();
