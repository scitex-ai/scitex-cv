"use strict";

const memoMarkerWidth = 32;
const memoGroupWidth = 88;
const memoMarkerGap = 2;

function memoMarkerPositions(notes, duration, width) {
  const timeX = (note) => Math.min(1, note.t_start / duration) * width;
  const pitch = memoMarkerWidth + memoMarkerGap;
  if (notes.length * pitch - memoMarkerGap <= width) {
    let leftmost = memoMarkerWidth / 2;
    return notes.map((note, index) => {
      const remaining = notes.length - index - 1;
      const rightmost = width - memoMarkerWidth / 2 - remaining * pitch;
      const x = Math.max(leftmost, Math.min(timeX(note), rightmost));
      leftmost = x + pitch;
      return { x, entries: [{ note, number: index + 1 }], target: timeX(note) };
    });
  }

  // Reserve enough width for the count label in every occupied time interval.
  const count = Math.max(1, Math.floor(width / (memoGroupWidth + memoMarkerGap)));
  const interval = width / count;
  const bins = Array.from({ length: count }, () => []);
  notes.forEach((note, index) => {
    const bin = Math.min(count - 1, Math.floor(timeX(note) / interval));
    bins[bin].push({ note, number: index + 1 });
  });
  return bins.flatMap((entries, index) => {
    if (!entries.length) return [];
    const first = timeX(entries[0].note);
    const last = timeX(entries.at(-1).note);
    const target = (first + last) / 2;
    const size = entries.length === 1 ? memoMarkerWidth : memoGroupWidth;
    const inset = Math.min((size + memoMarkerGap) / 2, interval / 2);
    const x = Math.max(index * interval + inset, Math.min(target, (index + 1) * interval - inset));
    return [{ x, entries, target }];
  });
}

function memoMarkerStem(x, target, width) {
  const namespace = "http://www.w3.org/2000/svg";
  const stem = document.createElementNS(namespace, "svg");
  stem.setAttribute("aria-hidden", "true");
  stem.setAttribute("viewBox", "0 0 " + width + " 6");
  const line = document.createElementNS(namespace, "line");
  line.setAttribute("x1", target);
  line.setAttribute("y1", 0);
  line.setAttribute("x2", x);
  line.setAttribute("y2", 6);
  stem.append(line);
  return stem;
}
