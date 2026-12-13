// Puts a "Download" button next to Like and Share on YouTube videos and Shorts.
(() => {
  const ID = "omnigrab-btn";
  const og = (url, kind) => {
    const a = document.createElement("a");
    a.href = "omnigrab://download?" + new URLSearchParams({ url, kind }).toString();
    document.body.appendChild(a); a.click(); a.remove();
  };
  const cleanUrl = () => {
    const u = new URL(location.href);
    if (u.pathname.startsWith("/shorts/")) return u.origin + u.pathname;
    const v = u.searchParams.get("v");
    return v ? `${u.origin}/watch?v=${encodeURIComponent(v)}` : "";
  };
  const icon = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 4v11m0 0l-4.5-4.5M12 15l4.5-4.5M5 19.5h14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function build() {
    const wrap = document.createElement("div");
    wrap.id = ID;
    wrap.innerHTML = `<button class="og-main" title="Download with OmniGrab">${icon}<span>Download</span></button>` +
      `<button class="og-more" aria-label="More download choices" aria-expanded="false"><svg viewBox="0 0 24 24" width="16" height="16"><path d="M7 10l5 5 5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>` +
      `<div class="og-menu" hidden><button data-k="video">Video (best quality)</button><button data-k="audio">Only the sound (MP3)</button></div>`;
    const menu = wrap.querySelector(".og-menu"), more = wrap.querySelector(".og-more");
    wrap.querySelector(".og-main").onclick = () => { const u = cleanUrl(); if (u) og(u, "video"); };
    more.onclick = (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; more.setAttribute("aria-expanded", String(!menu.hidden)); };
    menu.onclick = (e) => { const b = e.target.closest("button[data-k]"); if (!b) return; menu.hidden = true; const u = cleanUrl(); if (u) og(u, b.dataset.k); };
    document.addEventListener("click", () => { menu.hidden = true; more.setAttribute("aria-expanded", "false"); });
    return wrap;
  }

  function place() {
    if (!cleanUrl()) { document.getElementById(ID)?.remove(); return; }
    if (document.getElementById(ID)) return;
    const shorts = location.pathname.startsWith("/shorts/");
    const spot = shorts
      ? document.querySelector("ytd-reel-video-renderer[is-active] #actions, ytd-shorts #actions")
      : document.querySelector("#top-level-buttons-computed, ytd-watch-metadata #actions-inner #menu");
    if (!spot) return;
    const b = build();
    if (shorts) b.classList.add("og-shorts");
    spot.prepend(b);
  }

  let t = 0;
  const later = () => { clearTimeout(t); t = setTimeout(place, 400); };
  document.addEventListener("yt-navigate-finish", later);
  new MutationObserver(later).observe(document.documentElement, { childList: true, subtree: true });
  later();
})();
