/* Interaction feedback stays separate from the controls' native actions. */
(() => {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const controls = "button:not(:disabled), a[href]:not(.skip), summary";

  function ripple(event, keyboard = false) {
    if (reduceMotion.matches || !(event.target instanceof Element)) return;
    const control = event.target.closest(controls);
    if (!control || control.closest('[inert], [aria-disabled="true"]')) return;
    const bounds = control.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const x = keyboard ? bounds.width / 2 : event.clientX - bounds.left;
    const y = keyboard ? bounds.height / 2 : event.clientY - bounds.top;
    const radius = Math.hypot(Math.max(x, bounds.width - x), Math.max(y, bounds.height - y));
    const wave = document.createElement("span");
    wave.className = "motion-wave";
    wave.setAttribute("aria-hidden", "true");
    wave.style.width = wave.style.height = `${radius * 2}px`;
    wave.style.left = `${x - radius}px`;
    wave.style.top = `${y - radius}px`;
    control.append(wave);
    wave.addEventListener("animationend", () => wave.remove(), {once: true});
    // Also clean up if motion preferences change or the control becomes hidden.
    window.setTimeout(() => wave.remove(), 650);
  }

  document.addEventListener("pointerdown", event => {
    if (event.isPrimary && event.button === 0) ripple(event);
  }, {passive: true});
  document.addEventListener("click", event => {
    if (event.detail === 0) ripple(event, true);
  }, {capture: true});

  const glyph = document.querySelector(".welcome-glyph");
  if (!glyph) return;
  let drag = null;
  let spring = null;
  const limit = (value, max) => Math.max(-max, Math.min(max, value));

  function reset() {
    if (spring) spring.cancel();
    spring = null;
    glyph.style.removeProperty("translate");
    glyph.style.removeProperty("rotate");
    delete glyph.dataset.dragging;
    if (drag && glyph.hasPointerCapture(drag.id)) glyph.releasePointerCapture(drag.id);
    drag = null;
  }

  glyph.addEventListener("pointerdown", event => {
    if (reduceMotion.matches || !event.isPrimary || event.button !== 0 || drag) return;
    reset();
    drag = {id: event.pointerId, left: event.clientX, top: event.clientY, x: 0, y: 0};
    glyph.dataset.dragging = "";
    glyph.setPointerCapture(event.pointerId);
  });
  glyph.addEventListener("pointermove", event => {
    if (!drag || event.pointerId !== drag.id) return;
    drag.x = limit((event.clientX - drag.left) * 0.55, 40);
    drag.y = limit((event.clientY - drag.top) * 0.55, 28);
    glyph.style.translate = `${drag.x}px ${drag.y}px`;
    glyph.style.rotate = `${drag.x * 0.24}deg`;
  }, {passive: true});
  glyph.addEventListener("pointerup", event => {
    if (!drag || event.pointerId !== drag.id) return;
    const {x, y} = drag;
    reset();
    if (!glyph.animate || reduceMotion.matches || (x === 0 && y === 0)) return;
    spring = glyph.animate([
      {translate: `${x}px ${y}px`, rotate: `${x * 0.24}deg`},
      {translate: `${-x * 0.18}px ${-y * 0.18}px`, rotate: `${-x * 0.04}deg`, offset: 0.58},
      {translate: "0px 0px", rotate: "0deg"}
    ], {duration: 420, easing: "cubic-bezier(.2,.68,.3,1)"});
  });
  glyph.addEventListener("pointercancel", reset);
  glyph.addEventListener("lostpointercapture", () => { if (drag) reset(); });
  reduceMotion.addEventListener("change", reset);
})();
