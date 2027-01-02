"use strict";

function trackReviewViewport(root, editor) {
  const phone = matchMedia(
    "(max-width: 600px), (max-height: 500px) and (pointer: coarse)",
  );
  const local = window.visualViewport;
  let frame, parentViewport;
  try {
    frame = window.frameElement;
    if (frame) parentViewport = window.parent.visualViewport;
  } catch {
    // Use this document's viewport in cross-origin frames.
  }

  function update() {
    if (
      !phone.matches ||
      (local?.scale ?? 1) > 1.05 ||
      (parentViewport?.scale ?? 1) > 1.05
    ) {
      root.removeAttribute("data-keyboard");
      root.style.removeProperty("--review-visible-height");
      root.style.removeProperty("--review-visible-top");
      return;
    }
    let top = local?.offsetTop ?? 0;
    let bottom = top + (local?.height ?? innerHeight);
    if (frame && parentViewport) {
      const frameTop = frame.getBoundingClientRect().top + frame.clientTop;
      top = Math.max(top, parentViewport.offsetTop - frameTop);
      bottom = Math.min(
        bottom,
        parentViewport.offsetTop + parentViewport.height - frameTop,
      );
    }
    const height = Math.max(1, bottom - top);
    root.style.setProperty("--review-visible-height", height + "px");
    root.style.setProperty("--review-visible-top", top + "px");
    root.toggleAttribute(
      "data-keyboard",
      editor.contains(document.activeElement) &&
        (innerHeight - height > 80 || height < 560),
    );
  }

  local?.addEventListener("resize", update);
  local?.addEventListener("scroll", update);
  if (frame && parentViewport) {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    parentViewport.addEventListener("resize", update, options);
    parentViewport.addEventListener("scroll", update, options);
    window.parent.addEventListener("scroll", update, options);
    window.addEventListener("pagehide", (event) => {
      if (!event.persisted) controller.abort();
    });
  }
  phone.addEventListener("change", update);
  editor.addEventListener("focusin", update);
  editor.addEventListener("focusout", () => requestAnimationFrame(update));
  update();
}
