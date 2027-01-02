"use strict";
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
const canDelete = root.dataset.canDelete === "yes";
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
const languageKey = "scitex-cv-film-language";
try {
  const remembered = sessionStorage.getItem(languageKey);
  if (remembered === "ja" || remembered === "en") language = remembered;
} catch {
  // The host may block browser storage in an embedded page.
}
let data = { notes: [], version: "", older: 0 };
let point = null;
let writingAt = null;
let editing = null;
let draftId = null;
let selectedNote = null;
let pendingSeek = null;
let resume = false;
let saving = false;
let status = "";
let error = false;

const label = (key) => words[language][key];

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
  translateFilmList(root, language);
  input.placeholder = label(input.dataset.placeholder);
  showMemoLength(input, get("noteLength"), language);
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

function hasFilmLength() {
  return !video.error && Number.isFinite(video.duration) && video.duration > 0;
}

function seekTo(time) {
  pendingSeek = hasFilmLength() ? null : time;
  if (pendingSeek === null) video.currentTime = Math.min(time, video.duration);
}

function tick() {
  seek.disabled = !hasFilmLength();
  seek.max = seek.disabled ? 0 : video.duration;
  seek.value = video.currentTime;
  seek.setAttribute("aria-valuetext", clock(video.currentTime));
  get("time").textContent = clock(writingAt ?? video.currentTime);
}

function saveDraft() {
  showMemoLength(input, get("noteLength"), language);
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
    const entry = document.cookie
      .split("; ")
      .find((item) => item.startsWith(prefix));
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
      authorCookie +
      "=" +
      encodeURIComponent(name) +
      "; Path=/; SameSite=Strict; Max-Age=" +
      (name ? 31536000 : 0);
  } catch {}
}

function restoreDraft() {
  try {
    const draft = JSON.parse(sessionStorage.getItem(draftKey));
    if (!draft || draft.version !== data.version) return;
    input.value = draft.text;
    showMemoLength(input, get("noteLength"), language);
    author.value = fixedAuthor || draft.by || author.value;
    writingAt = draft.t;
    point = draft.box;
    editing = draft.editing;
    draftId = draft.draftId;
    if (writingAt !== null) seekTo(writingAt);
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
  seekTo(note.t_start);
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
  const width = markers.clientWidth;
  if (!hasFilmLength() || width <= 0) return;
  for (const { x, entries, target } of memoMarkerPositions(data.notes, video.duration, width)) {
    const grouped = entries.length > 1;
    const text = grouped ? label("memoCount").replace("{count}", entries.length) : entries[0].number;
    let next = 0;
    const marker = node("button", text, () => {
      if (!releaseEmptyDraft()) return;
      const entry = entries[next];
      selectMemo(entry);
      next = (next + 1) % entries.length;
      describeNext();
    }, grouped ? "memo-group" : "");
    function describeNext() {
      const { number, note } = entries[next];
      const description = label("note") + " " + number + " · " + clock(note.t_start);
      marker.title = grouped ? text + " · " + description : description;
      marker.setAttribute("aria-label", marker.title);
    }
    marker.style.left = x + "px";
    describeNext();
    if (Math.abs(x - target) >= 1) markers.append(memoMarkerStem(x, target, width));
    markers.append(marker);
  }
}

function selectMemo({ note, number }) {
  selectedNote = note.id;
  jump(note);
  timeline.querySelector("[aria-current]")?.removeAttribute("aria-current");
  const row = timeline.children[number - 1];
  row.setAttribute("aria-current", "true");
  const listBounds = timeline.getBoundingClientRect();
  const rowBounds = row.getBoundingClientRect();
  if (rowBounds.top < listBounds.top) timeline.scrollTop += rowBounds.top - listBounds.top;
  else if (rowBounds.bottom > listBounds.bottom) timeline.scrollTop += rowBounds.bottom - listBounds.bottom;
}

function drawPlayback() {
  get("play").textContent = label(video.paused ? "play" : "pause");
  get("fullscreen").textContent = label(
    document.fullscreenElement ? "exit" : "fullscreen",
  );
}

function draw() {
  const chooseAnother = get("chooseAnother");
  chooseAnother.setAttribute(
    "aria-label",
    title + " · " + label("chooseAnother"),
  );
  chooseAnother.title = label("chooseAnother");
  drawPlayback();
  get("older").textContent = data.older
    ? label("older") + ": " + data.older
    : "";
  timeline.replaceChildren();
  for (const [index, note] of data.notes.entries()) {
    const row = node("li", "");
    if (note.id === selectedNote) row.setAttribute("aria-current", "true");
    row.append(
      node("button", clock(note.t_start), () => {
        if (releaseEmptyDraft()) selectMemo({ note, number: index + 1 });
      }),
      node("span", note.text || label("pinOnly"), null, "words"),
      node("small", (note.by || label("unknownAuthor")) + " · " + label(note.state + "State")),
    );
    if (writable && fixedAuthor && note.by === fixedAuthor) {
      row.append(node("button", label("edit"), () => {
        if (releaseEmptyDraft()) edit(note);
      }));
    }
    if (writable) {
      row.append(
        node("button", label(note.state === "open" ? "done" : "reopen"), () => {
          change(
            { ...note, state: note.state === "open" ? "done" : "open" },
            note,
            false,
          );
        }),
      );
    }
    if (canDelete && note.by === fixedAuthor) {
      row.append(node("button", label("deleteMemo"), () => {
        if (!saving && window.confirm(label("confirmDelete"))) change(null, note, false);
      }));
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
    if (note === null && editing?.id === id) clearDraft();
    if (fromEditor) {
      clearDraft();
      if (resume) video.play().catch(() => {});
      resume = false;
    }
    draw();
    drawMarkers();
    showStatus(note === null ? "deleted" : "saved");
  } catch {
    showStatus(note === null ? "deleteFailed" : "failed", true);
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
  try {
    sessionStorage.setItem(languageKey, language);
  } catch {}
  translate();
});
translate();

if (!source) {
  get("pickerHeading").append(get("language").closest("label"));
} else {
  get("player").hidden = false;
  const chooseAnother = get("chooseAnother");
  chooseAnother.hidden = !chooseAnother.getAttribute("href");
  chooseAnother.textContent = title;
  get("filmTitle").textContent = title;
  get("filmTitle").hidden = !chooseAnother.hidden;
  editor.hidden = !writable;
  trackReviewViewport(root, editor);
  get("authorLabel").hidden = Boolean(fixedAuthor);
  author.value =
    fixedAuthor ||
    (location.hostname === "127.0.0.1" ? rememberedAuthor() : "");
  author.required = !fixedAuthor;
  video.src = source;
  const refreshTimeline = () => {
    if (pendingSeek !== null && hasFilmLength()) seekTo(pendingSeek);
    tick();
    drawMarkers();
    showPin();
  };
  video.addEventListener("loadedmetadata", refreshTimeline);
  video.addEventListener("durationchange", refreshTimeline);
  video.addEventListener("error", () => {
    refreshTimeline();
    showStatus("videoFailed", true);
  });
  video.addEventListener("timeupdate", tick);
  video.addEventListener("play", drawPlayback);
  let markerWidth = markers.clientWidth;
  const markerResize = new ResizeObserver(() => {
    if (markers.clientWidth === markerWidth) return;
    markerWidth = markers.clientWidth;
    drawMarkers();
  });
  markerResize.observe(markers.parentElement);
  video.addEventListener("pause", drawPlayback);
  seek.addEventListener("input", () => {
    const time = Number(seek.value);
    releaseEmptyDraft();
    seekTo(time);
    tick();
  });
  get("picture").addEventListener("click", pinAt);
  new ResizeObserver(showPin).observe(video);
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
  document.addEventListener("fullscreenchange", drawPlayback);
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
