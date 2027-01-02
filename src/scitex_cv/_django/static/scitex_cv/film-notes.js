"use strict";

const words = {
  en: {
    title: "Film notes",
    file: "Film path in project",
    openFilm: "Open film",
    play: "Play",
    pause: "Pause",
    seek: "Film position",
    fullscreen: "Full screen",
    exit: "Exit full screen",
    note: "Memo",
    hint: "Click the picture to pin a spot, or start typing a memo.",
    by: "By",
    save: "Save memo",
    cancel: "Cancel",
    saved: "Saved beside the film.",
    pinOnly: "Pin only",
    edit: "Edit",
    done: "Mark done",
    reopen: "Reopen",
    language: "Language",
    readOnly: "You have read access to this film.",
    failed: "Could not save. Your text is still here.",
    loadFailed: "Could not read the notes.",
    videoFailed: "This browser could not play the film.",
    older: "Memos for earlier film versions",
    openState: "Open",
    doneState: "Done",
    conflict:
      "The film or memo changed. Notes were refreshed. Your text is still here.",
  },
  ja: {
    title: "動画メモ",
    file: "プロジェクト内の動画パス",
    openFilm: "動画を開く",
    play: "再生",
    pause: "一時停止",
    seek: "動画の時刻",
    fullscreen: "全画面",
    exit: "全画面を終了",
    note: "メモ",
    hint: "気になる所を押して印を付けるか、そのままメモを書きます。",
    by: "記入者",
    save: "メモを保存",
    cancel: "取り消す",
    saved: "動画と同じ場所に保存しました。",
    pinOnly: "印のみ",
    edit: "直す",
    done: "対応済みにする",
    reopen: "未対応に戻す",
    language: "言語",
    readOnly: "この動画は閲覧できます。",
    failed: "保存できませんでした。文は欄に残っています。",
    loadFailed: "メモを読み込めませんでした。",
    videoFailed: "このブラウザで動画を再生できません。",
    older: "別の版のメモ",
    openState: "未対応",
    doneState: "対応済み",
    conflict:
      "動画またはメモが更新されました。一覧を読み直しました。文は欄に残っています。",
  },
};

const get = (id) => document.getElementById(id);
const root = get("review");
const {
  video: source,
  notes: endpoint,
  author: fixedAuthor,
  csrf,
  title,
} = root.dataset;
const writable = root.dataset.writable === "yes";
const video = root.querySelector("video");
const editor = get("editor");
const input = get("note");
const author = get("author");
const pin = get("pin");
const seek = get("seek");
const markers = get("markers");
const authorCookie = "scitex_cv_film_notes_author";
const timeline = get("notes");
const draftKey = "scitex-cv-film-notes:" + endpoint;
let language = document.documentElement.lang.startsWith("ja") ? "ja" : "en";
let data = { notes: [], version: "", older: 0 };
let point = null;
let writingAt = null;
let editing = null;
let draftId = null;
let resume = false;
let saving = false;
let status = "";
let error = false;

const label = (key) => words[language][key];
const clock = (time) => {
  const seconds = Math.floor(time);
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
};

function showStatus(key = "", bad = false) {
  status = key;
  error = bad;
  get("status").textContent = status ? label(status) : "";
  get("status").classList.toggle("error", error);
}

function translate() {
  document.documentElement.lang = language;
  document.title = label("title");
  get("language").value = language;
  for (const element of root.querySelectorAll("[data-word]")) {
    element.textContent = label(element.dataset.word);
  }
  for (const element of root.querySelectorAll("[data-label]")) {
    element.setAttribute("aria-label", label(element.dataset.label));
  }
  input.placeholder = label(input.dataset.placeholder);
  showStatus(status, error);
  draw();
  drawMarkers();
}

function layout() {
  const w = video.clientWidth;
  const h = video.clientHeight;
  const scale = Math.min(w / video.videoWidth, h / video.videoHeight);
  const width = video.videoWidth * scale;
  const height = video.videoHeight * scale;
  return { left: (w - width) / 2, top: (h - height) / 2, width, height };
}

function showPin() {
  pin.hidden = !point || !video.videoWidth;
  if (pin.hidden) return;
  const { left, top, width, height } = layout();
  const [x0, y0, x1, y1] = point;
  pin.style.left = left + x0 * width + "px";
  pin.style.top = top + y0 * height + "px";
  pin.style.width = (x1 - x0) * width + "px";
  pin.style.height = (y1 - y0) * height + "px";
}

function pinAt(event) {
  if (!writable || !video.videoWidth || saving) return;
  const picture = video.getBoundingClientRect();
  const { left, top, width, height } = layout();
  const x = (event.clientX - picture.left - left) / width;
  const y = (event.clientY - picture.top - top) / height;
  if (x < 0 || y < 0 || x > 1 || y > 1) return;
  hold();
  const rx = 14 / width;
  const ry = 14 / height;
  point = [
    Math.max(0, x - rx),
    Math.max(0, y - ry),
    Math.min(1, x + rx),
    Math.min(1, y + ry),
  ];
  showPin();
  input.focus();
  saveDraft();
}

function hold() {
  if (writingAt !== null) return;
  resume = !video.paused;
  video.pause();
  writingAt = video.currentTime;
  point = null;
  tick();
}

function tick() {
  seek.max = Number.isFinite(video.duration) ? video.duration : 0;
  seek.value = video.currentTime;
  seek.setAttribute("aria-valuetext", clock(video.currentTime));
  get("time").textContent = clock(writingAt ?? video.currentTime);
}

function saveDraft() {
  try {
    if (input.value || (point && writingAt !== null)) {
      sessionStorage.setItem(
        draftKey,
        JSON.stringify({
          text: input.value,
          t: writingAt,
          box: point,
          by: author.value,
          editing,
          draftId,
          version: data.version,
        }),
      );
    } else sessionStorage.removeItem(draftKey);
  } catch {}
}

// The loopback port changes between films. A host-only cookie is shared across
// those ports, while drafts stay in the tab and the selected film's origin.
function rememberedAuthor() {
  try {
    const prefix = authorCookie + "=";
    const entry = document.cookie.split("; ").find((item) => item.startsWith(prefix));
    return entry ? decodeURIComponent(entry.slice(prefix.length)) : "";
  } catch {
    return "";
  }
}

function rememberAuthor() {
  if (fixedAuthor || location.hostname !== "127.0.0.1") return;
  const name = author.value.trim();
  try {
    document.cookie =
      authorCookie + "=" + encodeURIComponent(name) +
      "; Path=/; SameSite=Strict; Max-Age=" + (name ? 31536000 : 0);
  } catch {}
}

function restoreDraft() {
  try {
    const draft = JSON.parse(sessionStorage.getItem(draftKey));
    if (!draft || draft.version !== data.version) return;
    input.value = draft.text;
    author.value = fixedAuthor || draft.by || author.value;
    writingAt = draft.t;
    point = draft.box;
    editing = draft.editing;
    draftId = draft.draftId;
    if (writingAt !== null) video.currentTime = writingAt;
    showPin();
    tick();
  } catch {}
}

function clearDraft() {
  input.value = "";
  writingAt = null;
  point = null;
  editing = null;
  draftId = null;
  showPin();
  tick();
  saveDraft();
}

function releaseEmptyDraft() {
  if (saving || input.value.trim()) return false;
  if (writingAt !== null || point) clearDraft();
  resume = false;
  return true;
}

function jump(note) {
  video.pause();
  video.currentTime = note.t_start;
  point = note.box ?? null;
  showPin();
  tick();
}

function edit(note) {
  if (saving) return;
  jump(note);
  editing = note;
  writingAt = note.t_start;
  input.value = note.text;
  input.focus();
  tick();
  saveDraft();
}

function node(tag, text, action, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (tag === "button") element.type = "button";
  if (action) element.addEventListener("click", action);
  if (className) element.className = className;
  return element;
}

function drawMarkers() {
  markers.replaceChildren();
  if (!Number.isFinite(video.duration) || video.duration <= 0) return;
  const gap = Number.parseFloat(getComputedStyle(markers).fontSize) * 2;
  const width = Math.max(0, markers.clientWidth - gap);
  const lanes = [];
  for (const [index, note] of data.notes.entries()) {
    const fraction = Math.min(1, note.t_start / video.duration);
    const position = width * fraction;
    let lane = lanes.find((item) => position - item.last >= gap);
    if (!lane) {
      lane = { row: node("div", "", null, "marker-lane"), last: 0 };
      lanes.push(lane);
      markers.append(lane.row);
    }
    lane.last = position;
    const number = String(index + 1);
    const marker = node("button", number, () => {
      if (releaseEmptyDraft()) jump(note);
    });
    marker.style.left = fraction * 100 + "%";
    marker.title = label("note") + " " + number + " · " + clock(note.t_start);
    marker.setAttribute("aria-label", marker.title);
    lane.row.append(marker);
  }
}

function draw() {
  get("play").textContent = label(video.paused ? "play" : "pause");
  get("fullscreen").textContent = label(
    document.fullscreenElement ? "exit" : "fullscreen",
  );
  get("older").textContent = data.older
    ? label("older") + ": " + data.older
    : "";
  timeline.replaceChildren();
  for (const note of data.notes) {
    const row = node("li", "");
    row.append(
      node("button", clock(note.t_start), () => {
        if (releaseEmptyDraft()) jump(note);
      }),
      node("span", note.text || label("pinOnly"), null, "words"),
      node("small", note.by + " · " + label(note.state + "State")),
    );
    if (writable) {
      row.append(
        node("button", label("edit"), () => {
          if (releaseEmptyDraft()) edit(note);
        }),
        node("button", label(note.state === "open" ? "done" : "reopen"), () => {
          change(
            { ...note, state: note.state === "open" ? "done" : "open" },
            note,
            false,
          );
        }),
      );
    }
    timeline.append(row);
  }
}

async function load() {
  const response = await fetch(endpoint, { cache: "no-store" });
  if (!response.ok) throw Error("notes unavailable");
  data = await response.json();
  draw();
  drawMarkers();
}

async function change(note, previous, fromEditor) {
  if (saving || !data.version) return;
  saving = true;
  get("save").disabled = true;
  try {
    const id = previous?.id ?? (draftId ??= crypto.randomUUID());
    if (fromEditor) saveDraft();
    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRFToken": csrf } : {}),
      },
      body: JSON.stringify({
        id,
        rev: previous?.rev ?? 0,
        version: data.version,
        note,
      }),
    });
    if (response.status === 409) {
      await load();
      if (fromEditor) {
        editing = data.notes.find((record) => record.id === id) ?? null;
        saveDraft();
      }
      showStatus("conflict", true);
      return;
    }
    if (!response.ok) throw Error("save failed");
    data = await response.json();
    if (fromEditor) {
      clearDraft();
      if (resume) video.play().catch(() => {});
      resume = false;
    }
    draw();
    drawMarkers();
    showStatus("saved");
  } catch {
    showStatus("failed", true);
  } finally {
    saving = false;
    get("save").disabled = false;
  }
}

function submit(event) {
  event.preventDefault();
  if (!input.value.trim() && !point) return input.focus();
  if (!video.videoWidth || !editor.reportValidity()) return;
  rememberAuthor();
  const time = writingAt ?? video.currentTime;
  const end = editing?.t_end ?? time;
  change(
    {
      t_start: time,
      t_end: end,
      box: point,
      text: input.value,
      by: fixedAuthor || author.value,
      state: editing?.state ?? "open",
    },
    editing,
    true,
  );
}

get("language").addEventListener("change", (event) => {
  language = event.target.value;
  translate();
});
translate();

if (!source) {
  const picker = get("picker");
  const project = new URL(location.href).searchParams.get("project");
  if (project) {
    const field = document.createElement("input");
    field.type = "hidden";
    field.name = "project";
    field.value = project;
    picker.append(field);
  }
  picker.hidden = false;
} else {
  get("player").hidden = false;
  get("filmTitle").textContent = title;
  editor.hidden = !writable;
  get("authorLabel").hidden = Boolean(fixedAuthor);
  author.value = fixedAuthor || (location.hostname === "127.0.0.1" ? rememberedAuthor() : "");
  author.required = !fixedAuthor;
  video.src = source;
  video.addEventListener("loadedmetadata", () => {
    tick();
    showPin();
  });
  video.addEventListener("error", () => showStatus("videoFailed", true));
  video.addEventListener("timeupdate", tick);
  video.addEventListener("play", draw);
  video.addEventListener("durationchange", drawMarkers);
  video.addEventListener("pause", draw);
  seek.addEventListener("input", () => {
    const time = Number(seek.value);
    releaseEmptyDraft();
    video.currentTime = time;
    tick();
  });
  get("picture").addEventListener("click", pinAt);
  new ResizeObserver(showPin).observe(video);
  new ResizeObserver(drawMarkers).observe(seek);
  get("play").addEventListener("click", () => {
    if (video.paused) {
      releaseEmptyDraft();
      video.play().catch(() => {});
    } else video.pause();
  });
  get("fullscreen").addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else root.requestFullscreen?.().catch(() => {});
  });
  document.addEventListener("fullscreenchange", draw);
  input.addEventListener("input", () => {
    if (input.value) hold();
    saveDraft();
  });
  author.addEventListener("input", saveDraft);
  author.addEventListener("change", rememberAuthor);
  get("cancel").addEventListener("click", () => {
    if (!saving) clearDraft();
  });
  editor.addEventListener("submit", submit);
  editor.addEventListener("keydown", (event) => {
    if (
      !event.isComposing &&
      (event.ctrlKey || event.metaKey) &&
      event.key === "Enter"
    ) {
      event.preventDefault();
      editor.requestSubmit();
    }
  });
  load()
    .then(() => {
      restoreDraft();
      if (!writable) showStatus("readOnly");
    })
    .catch(() => showStatus("loadFailed", true));
}
