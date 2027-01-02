"use strict";

const words = {
  en: {
    title: "Film notes",
    file: "Project films",
    chooseAnother: "Choose another film",
    chooseProject: "Choose a project to see its films.",
    noFilms: "This project has no MP4 films to open.",
    scanTruncated: "The search reached its limit, so some films may be missing.",
    unknownLength: "Length unavailable",
    unknownCount: "Memo count unavailable",
    oneOpen: "1 open memo",
    manyOpen: "{count} open memos",
    deleteMemo: "Delete",
    confirmDelete: "Delete this memo?",
    deleted: "Memo deleted.",
    deleteFailed: "Could not delete the memo.",
    play: "Play",
    pause: "Pause",
    seek: "Film position",
    fullscreen: "Full screen",
    exit: "Exit full screen",
    note: "Memo",
    memoCount: "{count} memos",
    memoLength: "{count} / {limit} characters",
    memoTooLong: "Memo not saved. All text is still here. Remove {excess} to save, or split the text into separate memos.",
    hint: "Click the picture to pin a spot, or start typing a memo.",
    by: "By",
    unknownAuthor: "Unknown author",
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
    file: "プロジェクトの動画",
    chooseAnother: "別の動画を選ぶ",
    chooseProject: "動画を見るにはプロジェクトを選んでください。",
    noFilms: "このプロジェクトに開ける MP4 動画はありません。",
    scanTruncated: "検索の上限に達したため、一覧に表示されていない動画があるかもしれません。",
    unknownLength: "再生時間不明",
    unknownCount: "メモ件数不明",
    oneOpen: "未対応メモ 1件",
    manyOpen: "未対応メモ {count}件",
    deleteMemo: "削除",
    confirmDelete: "このメモを削除しますか？",
    deleted: "メモを削除しました。",
    deleteFailed: "メモを削除できませんでした。",
    play: "再生",
    pause: "一時停止",
    seek: "動画の時刻",
    fullscreen: "全画面",
    exit: "全画面を終了",
    note: "メモ",
    memoCount: "メモ {count} 件",
    memoLength: "{count} / {limit} 字",
    memoTooLong: "メモは保存されていません。全文が欄に残っています。{excess} 字減らすか、複数のメモに分けてください。",
    hint: "気になる所を押して印を付けるか、そのままメモを書きます。",
    by: "記入者",
    unknownAuthor: "記入者不明",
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

function translateFilmList(root, language) {
  for (const count of root.querySelectorAll("[data-open-count]")) {
    const value = Number(count.dataset.openCount);
    count.textContent = words[language][value === 1 ? "oneOpen" : "manyOpen"].replace("{count}", value);
  }
  for (const row of root.querySelectorAll(".film-choice")) {
    const links = Array.from(row.querySelectorAll(".film-link"));
    const active = links.find((link) => link.dataset.edition === language) ?? links[0];
    for (const link of links) link.hidden = link !== active;
  }
}

function clock(time) {
  const seconds = Math.floor(time);
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function showMemoLength(input, output, language) {
  const count = Array.from(input.value).length;
  const limit = Number(input.dataset.limit);
  const excess = count - limit;
  const labels = words[language];
  const tally = labels.memoLength.replace("{count}", count).replace("{limit}", limit);
  const error = excess > 0 ? labels.memoTooLong.replace("{excess}", excess) : "";
  const message = error ? tally + ". " + error : tally;
  input.setCustomValidity(error ? message : "");
  input.setAttribute("aria-invalid", String(Boolean(error)));
  output.classList.toggle("error", Boolean(error));
  output.textContent = count < limit - 200 ? "" : message;
}
