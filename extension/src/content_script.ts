const PANEL_ID = "context-bridge-panel";

init();

function init() {
  if (document.getElementById(PANEL_ID)) {
    return;
  }
  const panel = document.createElement("div");
  panel.id = PANEL_ID;
  panel.style.cssText = [
    "position:fixed",
    "right:16px",
    "bottom:16px",
    "z-index:2147483647",
    "display:flex",
    "gap:8px",
    "font:13px system-ui,sans-serif"
  ].join(";");
  panel.appendChild(button("Attach Local Context", attachContext));
  panel.appendChild(button("Apply Last Reply", applyLastReply));
  document.documentElement.appendChild(panel);
}

function button(label: string, action: () => Promise<void>) {
  const node = document.createElement("button");
  node.textContent = label;
  node.style.cssText = [
    "border:1px solid #666",
    "background:#111",
    "color:#fff",
    "border-radius:6px",
    "padding:8px 10px",
    "cursor:pointer"
  ].join(";");
  node.addEventListener("click", () => {
    action().catch((error) => showToast(String(error)));
  });
  return node;
}

async function attachContext() {
  const task = prompt("Task or file/glob context request", "");
  if (task === null) {
    return;
  }
  const response = await chrome.runtime.sendMessage({
    method: task.trim() ? "select_context_for_task" : "pack_context",
    params: task.trim() ? { task } : {}
  });
  insertIntoComposer(response.result || response.error?.message || JSON.stringify(response));
}

async function applyLastReply() {
  const text = lastAssistantText();
  const match = text.match(/---\s*sempatch\s*---[\s\S]*---\s*end\s+sempatch\s*---/i);
  if (!match) {
    showToast("No SemPatch block found in the last reply.");
    return;
  }
  const response = await chrome.runtime.sendMessage({
    method: "apply_patches",
    params: { patch_text: match[0], write: false }
  });
  showToast(JSON.stringify(response.result || response, null, 2).slice(0, 3000));
}

function lastAssistantText() {
  const nodes = Array.from(document.querySelectorAll("article, [data-message-author-role='assistant'], .markdown"));
  const last = nodes[nodes.length - 1] as HTMLElement | undefined;
  return last?.innerText || document.body.innerText;
}

function insertIntoComposer(text: string) {
  const editable = document.querySelector("textarea, [contenteditable='true']") as HTMLTextAreaElement | HTMLElement | null;
  if (!editable) {
    navigator.clipboard.writeText(text);
    showToast("Context copied to clipboard.");
    return;
  }
  if (editable instanceof HTMLTextAreaElement) {
    editable.value = text;
    editable.dispatchEvent(new Event("input", { bubbles: true }));
  } else {
    editable.textContent = text;
    editable.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
  }
}

function showToast(text: string) {
  const toast = document.createElement("pre");
  toast.textContent = text;
  toast.style.cssText = [
    "position:fixed",
    "right:16px",
    "bottom:64px",
    "z-index:2147483647",
    "max-width:520px",
    "max-height:380px",
    "overflow:auto",
    "white-space:pre-wrap",
    "background:#111",
    "color:#fff",
    "border:1px solid #555",
    "border-radius:6px",
    "padding:12px",
    "font:12px ui-monospace,monospace"
  ].join(";");
  document.documentElement.appendChild(toast);
  setTimeout(() => toast.remove(), 9000);
}
