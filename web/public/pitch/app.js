(() => {
  document.documentElement.classList.add("js");

  const scenes = [...document.querySelectorAll(".scene")];
  const railLinks = [...document.querySelectorAll(".rail a")];
  const progressFill = document.getElementById("progress-fill");
  const currentIndex = document.getElementById("current-index");
  const previousButton = document.getElementById("prev-slide");
  const nextButton = document.getElementById("next-slide");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let activeIndex = -1;
  let ticking = false;
  let countAnimated = false;
  let startRadarDemo = () => {};

  function animateCatalogCount() {
    if (countAnimated) return;
    countAnimated = true;
    const element = document.querySelector(".data-count");
    if (!element || reducedMotion.matches) return;

    const target = Number(element.dataset.value);
    const formatter = new Intl.NumberFormat("ru-RU");
    const start = performance.now();
    const duration = 1100;
    const draw = (now) => {
      const fraction = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - fraction, 4);
      element.textContent = formatter.format(Math.round(target * eased));
      if (fraction < 1) requestAnimationFrame(draw);
    };
    requestAnimationFrame(draw);
  }

  function setActive(index) {
    if (index === activeIndex || index < 0 || index >= scenes.length) return;
    activeIndex = index;
    scenes.forEach((scene, sceneIndex) => {
      scene.classList.toggle("is-active", sceneIndex === index);
    });
    railLinks.forEach((link, linkIndex) => {
      if (linkIndex === index) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    });
    document.body.dataset.tone = scenes[index].dataset.tone;
    document.body.dataset.scene = String(index);
    currentIndex.textContent = String(index + 1).padStart(2, "0");
    progressFill.style.width = `${((index + 1) / scenes.length) * 100}%`;
    previousButton.disabled = index === 0;
    nextButton.disabled = index === scenes.length - 1;
    if (index === 1) animateCatalogCount();
    if (index === 6) startRadarDemo();
  }

  function setupPitchRadar() {
    const root = document.getElementById("pitch-radar");
    const svg = document.getElementById("pitch-radar-graphic");
    const hint = document.getElementById("pitch-radar-hint");
    if (!root || !svg || !hint) return;

    const ns = "http://www.w3.org/2000/svg";
    const axes = ["Безопасность", "Код", "Активность", "Документация", "CI/CD", "Issues"];
    const series = [
      { id: "lucx", name: "alexeylcp/lucx-ui", color: "#94a9ff", values: [null, 97.2, 86.2, 72.1, null, null] },
      { id: "typing", name: "mezentsevs/typing-trainer", color: "#65d49b", values: [null, 99.5, 67.9, 58.1, 0, null] },
    ];
    const cx = 260;
    const cy = 210;
    const radius = 150;
    let selectedId = null;
    let hoveredId = null;
    let demoStarted = false;
    let userInteracted = false;
    const buttons = [...root.querySelectorAll("[data-pitch-series]")];
    const groups = new Map();

    const point = (index, value) => {
      const angle = (Math.PI * 2 * index) / axes.length - Math.PI / 2;
      const length = (value / 100) * radius;
      return [cx + Math.cos(angle) * length, cy + Math.sin(angle) * length];
    };
    const node = (tag, attributes = {}) => {
      const element = document.createElementNS(ns, tag);
      Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, String(value)));
      return element;
    };
    const pointsString = (level) => axes.map((_, index) => point(index, level).join(",")).join(" ");

    [25, 50, 75, 100].forEach((level) => {
      svg.append(node("polygon", { points: pointsString(level), class: "pitch-radar-grid", "data-outer": level === 100 }));
    });
    axes.forEach((label, index) => {
      const [x, y] = point(index, 100);
      const [lx, ly] = point(index, 121);
      const missingForBoth = series.every((item) => item.values[index] === null);
      svg.append(node("line", { x1: cx, y1: cy, x2: x, y2: y, class: "pitch-radar-axis", "stroke-dasharray": missingForBoth ? "3 5" : "none" }));
      const text = node("text", {
        x: lx,
        y: ly,
        class: missingForBoth ? "pitch-radar-label is-missing" : "pitch-radar-label",
        "text-anchor": Math.abs(lx - cx) < 25 ? "middle" : lx > cx ? "start" : "end",
        "dominant-baseline": "middle",
      });
      text.textContent = label;
      svg.append(text);
      if (missingForBoth) {
        const status = node("text", { x: lx, y: ly + 13, class: "pitch-radar-label-note", "text-anchor": text.getAttribute("text-anchor") });
        status.textContent = "нет данных";
        svg.append(status);
      }
    });

    function applyFocus() {
      const focusedId = hoveredId ?? selectedId;
      for (const [id, group] of groups) {
        group.classList.toggle("is-focused", focusedId === id);
        group.classList.toggle("is-muted", Boolean(focusedId && focusedId !== id));
      }
      buttons.forEach((button) => {
        const id = button.dataset.pitchSeries;
        button.classList.toggle("is-focused", focusedId === id);
        button.classList.toggle("is-muted", Boolean(focusedId && focusedId !== id));
        button.setAttribute("aria-pressed", String(selectedId === id));
      });
      const chosen = series.find((item) => item.id === focusedId);
      hint.textContent = chosen
        ? `${chosen.name} · ${selectedId === focusedId ? "выделен; нажмите повторно, чтобы снять выбор" : "нажмите, чтобы закрепить выбор"}`
        : "Наведите или нажмите на репозиторий";
    }

    series.forEach((item) => {
      const group = node("g", { class: "pitch-radar-series", "data-series": item.id });
      const present = item.values.map((value, index) => value === null ? null : { index, value }).filter(Boolean);
      const polygon = node("polygon", { points: present.map(({ index, value }) => point(index, value).join(",")).join(" "), fill: item.color, class: "pitch-radar-area" });
      group.append(polygon);
      present.forEach(({ index, value }, position) => {
        const next = present[(position + 1) % present.length];
        const [x1, y1] = point(index, value);
        const [x2, y2] = point(next.index, next.value);
        const bridged = (next.index - index + axes.length) % axes.length > 1;
        group.append(node("line", { x1, y1, x2, y2, stroke: item.color, class: "pitch-radar-edge", "stroke-dasharray": bridged ? "5 6" : "none", opacity: bridged ? .58 : 1 }));
      });
      present.forEach(({ index, value }) => {
        const [x, y] = point(index, value);
        const dot = node("circle", { cx: x, cy: y, r: 4.5, fill: item.color, class: "pitch-radar-dot" });
        const title = node("title");
        title.textContent = `${item.name}: ${axes[index]} ${value} из 100`;
        dot.append(title);
        group.append(dot);
      });
      group.addEventListener("pointerenter", () => { userInteracted = true; hoveredId = item.id; applyFocus(); });
      group.addEventListener("pointerleave", () => { hoveredId = null; applyFocus(); });
      group.addEventListener("click", () => { userInteracted = true; selectedId = selectedId === item.id ? null : item.id; applyFocus(); });
      group.style.cursor = "pointer";
      svg.append(group);
      groups.set(item.id, group);
    });

    buttons.forEach((button) => {
      const id = button.dataset.pitchSeries;
      button.addEventListener("pointerenter", () => { userInteracted = true; hoveredId = id; applyFocus(); });
      button.addEventListener("pointerleave", () => { hoveredId = null; applyFocus(); });
      button.addEventListener("focus", () => { userInteracted = true; hoveredId = id; applyFocus(); });
      button.addEventListener("blur", () => { hoveredId = null; applyFocus(); });
      button.addEventListener("click", () => { userInteracted = true; selectedId = selectedId === id ? null : id; applyFocus(); });
      button.addEventListener("keydown", (event) => {
        if (event.key === "Escape") { userInteracted = true; selectedId = null; hoveredId = null; applyFocus(); }
      });
    });

    root.classList.add("is-ready");
    applyFocus();
    startRadarDemo = () => {
      if (demoStarted || reducedMotion.matches) return;
      demoStarted = true;
      [[500, "lucx"], [1900, "typing"], [3300, null]].forEach(([delay, id]) => {
        window.setTimeout(() => {
          if (!userInteracted && activeIndex === 6) { hoveredId = id; applyFocus(); }
        }, delay);
      });
    };
  }

  function updateFromScroll() {
    ticking = false;
    const center = window.innerHeight * 0.48;
    let nearest = 0;
    let smallestDistance = Infinity;
    scenes.forEach((scene, index) => {
      const bounds = scene.getBoundingClientRect();
      const distance = Math.abs((bounds.top + bounds.bottom) / 2 - center);
      if (distance < smallestDistance) {
        smallestDistance = distance;
        nearest = index;
      }
    });
    setActive(nearest);
  }

  function requestScrollSync() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(updateFromScroll);
  }

  function goTo(index) {
    if (index < 0 || index >= scenes.length) return;
    scenes[index].scrollIntoView({ behavior: reducedMotion.matches ? "instant" : "smooth", block: "start" });
    setActive(index);
  }

  previousButton.addEventListener("click", () => goTo(activeIndex - 1));
  nextButton.addEventListener("click", () => goTo(activeIndex + 1));

  window.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (["ArrowDown", "ArrowRight", "PageDown", " "].includes(event.key)) {
      event.preventDefault();
      goTo(activeIndex + 1);
    } else if (["ArrowUp", "ArrowLeft", "PageUp"].includes(event.key)) {
      event.preventDefault();
      goTo(activeIndex - 1);
    } else if (event.key === "Home") {
      event.preventDefault();
      goTo(0);
    } else if (event.key === "End") {
      event.preventDefault();
      goTo(scenes.length - 1);
    }
  });

  window.addEventListener("scroll", requestScrollSync, { passive: true });
  window.addEventListener("resize", requestScrollSync, { passive: true });
  window.addEventListener("hashchange", requestScrollSync);
  setupPitchRadar();
  updateFromScroll();
  window.setTimeout(updateFromScroll, 120);
})();
