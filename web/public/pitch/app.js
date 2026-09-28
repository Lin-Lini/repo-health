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
  updateFromScroll();
  window.setTimeout(updateFromScroll, 120);
})();
