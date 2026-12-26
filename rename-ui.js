import { ref, computed, nextTick, watch } from "vue/dist/vue.esm-bundler.js";

export function tidy(stem) {
  let name = stem.replace(
    /^(?:\s*[【\[（(][^】\]）)]*(?:www\.|\.(?:com|cn|org|net|tv|cc|io|invalid)\b|下载站|资源站)[^】\]）)]*[】\]）)]\s*[-_. ]*)+/i,
    "",
  );
  // Only strip a release suffix starting at a recognized technical token.
  name = name.replace(
    /(?:^|[. _\[【(-]+)(?:[248]k|(?:hd|bd|uhd)?(?:480|576|720|1080|1440|2160|4320)[pi]|blu[ .-]?ray|web[ .-]?(?:dl|rip)|b[dr]rip|dvdrip|hdr10\+?|remux|[xh][ .-]?26[45]|hevc|av1|aac|dts)(?=$|[. _\]】)+-]).*$/i,
    "",
  );
  name = name.replace(/[._]+/g, " ").replace(/\s+/g, " ").trim();
  name = name
    .replace(/^(.*\S)\s+((?:19|20)\d\d)$/, "$1 ($2)")
    .replace(/\bS\d{1,2}E\d{1,3}\b/gi, (s) => s.toUpperCase());
  const year = stem.match(/(?:^|[. _(-])((?:19|20)\d{2})(?=$|[. _)-])/);
  if (name && year && !name.includes(year[1])) name += " (" + year[1] + ")";
  return name || stem;
}

export function useRename(api, entries, current, q, hover, flush) {
  const writable = ref(false),
    menu = ref(""),
    editor = ref(null),
    draft = ref(""),
    field = ref(null),
    review = ref(null),
    issue = ref(""),
    saving = ref(false),
    message = ref(""),
    dialog = ref(null);
  const ext = computed(
    () => editor.value?.name.slice(editor.value.name.lastIndexOf(".")) || "",
  );
  const proposal = computed(() =>
    editor.value ? tidy(editor.value.name.slice(0, -ext.value.length)) : "",
  );
  const undo = ref(null);
  try {
    undo.value = JSON.parse(
      localStorage.getItem("stellar.lastRename") || "null",
    );
  } catch {}
  function capabilities() {
    api("/capabilities")
      .then((r) => (writable.value = r.rename))
      .catch(() => (writable.value = false));
  }
  function showMenu(f, e) {
    if (!writable.value || saving.value) return;
    e.preventDefault();
    hover();
    menu.value = menu.value === f.path ? "" : f.path;
  }
  function cancel() {
    if (saving.value) return;
    dialog.value?.close();
    editor.value = null;
    menu.value = "";
    review.value = null;
    issue.value = "";
  }
  async function edit(f) {
    if (!writable.value || saving.value || current.value) return;
    cancel();
    hover();
    editor.value = f;
    message.value = "";
    draft.value = f.name.slice(0, -ext.value.length);
    await nextTick();
    field.value?.focus();
    field.value?.select();
  }
  function input(el) {
    field.value = el;
  }
  function apply(data) {
    for (const f of entries.value)
      if (f.path === data.old) {
        f.path = data.path;
        f.name = data.name;
      }
    if (q.value && !data.name.toLowerCase().includes(q.value.toLowerCase()))
      q.value = "";
    undo.value = data.undo
      ? { token: data.undo, name: data.name, old: data.old.split("/").pop() }
      : null;
    try {
      localStorage.setItem("stellar.lastRename", JSON.stringify(undo.value));
    } catch {}
    message.value = (data.undo ? "已改名为 " : "已恢复 ") + data.name;
  }
  async function submit() {
    if (saving.value || !editor.value) return;
    issue.value = "";
    saving.value = true;
    try {
      await flush();
      const data = await api("/rename", {
        path: editor.value.path,
        stem: draft.value.trim(),
        preview: review.value?.preview || "",
      });
      if (data.preview) {
        review.value = data;
        await nextTick();
        dialog.value.showModal();
      } else {
        apply(data);
        saving.value = false;
        cancel();
      }
    } catch (e) {
      issue.value = e.message;
    } finally {
      saving.value = false;
    }
  }
  async function revert() {
    if (saving.value || current.value || !undo.value) return;
    cancel();
    saving.value = true;
    try {
      await flush();
      apply(await api("/undo", { token: undo.value.token }));
    } catch (e) {
      message.value = e.message;
    } finally {
      saving.value = false;
    }
  }
  function back() {
    if (saving.value) return;
    dialog.value?.close();
    review.value = null;
    issue.value = "";
    nextTick(() => field.value?.focus());
  }
  watch(entries, cancel);
  window.addEventListener("pointerdown", (e) => {
    if (!e.target.closest(".filemenu,.more")) menu.value = "";
  });
  window.addEventListener("keydown", (e) => {
    if (current.value || !writable.value) return;
    if (e.key === "Escape" && !review.value) cancel();
  });
  return {
    writable,
    menu,
    editor,
    draft,
    review,
    issue,
    saving,
    message,
    dialog,
    ext,
    proposal,
    undo,
    edit,
    submit,
    cancel,
    showMenu,
    input,
    back,
    revert,
    capabilities,
  };
}
