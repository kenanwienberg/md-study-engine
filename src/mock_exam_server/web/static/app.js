(() => {
  const root = document.documentElement;

  // 1. Cupertino Light / Dark theme toggle
  document.addEventListener("click", (ev) => {
    const toggle = ev.target.closest("[data-toggle-theme]");
    if (!toggle) return;
    const isDark = root.getAttribute("data-theme") === "dark";
    if (isDark) {
      root.removeAttribute("data-theme");
      try {
        localStorage.setItem("cupertino-theme", "light");
      } catch {}
    } else {
      root.setAttribute("data-theme", "dark");
      try {
        localStorage.setItem("cupertino-theme", "dark");
      } catch {}
    }
  });

  // 2. Sidebar collapse (desktop) & slide-over drawer (split-screen / mobile)
  function isCompactViewport() {
    return window.innerWidth <= 960;
  }

  function closeDrawer() {
    root.classList.remove("sidebar-open");
  }

  document.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-close-sidebar]")) {
      closeDrawer();
      return;
    }

    const toggle = ev.target.closest("[data-toggle-sidebar]");
    if (toggle) {
      if (isCompactViewport()) {
        root.classList.toggle("sidebar-open");
      } else {
        const collapsed = root.classList.toggle("sidebar-collapsed");
        try {
          localStorage.setItem("cupertino-sidebar", collapsed ? "collapsed" : "expanded");
        } catch {}
      }
      return;
    }

    // Close mobile drawer when selecting an anchor link inside the sidebar
    if (isCompactViewport() && ev.target.closest(".sidebar a[href^='#']")) {
      closeDrawer();
    }
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && root.classList.contains("sidebar-open")) {
      closeDrawer();
    }
  });

  // 3. Live Quiz Filter & Quick-Tag filter on Home
  const filterInput = document.getElementById("quiz-filter-input");
  const quizItems = Array.from(document.querySelectorAll("[data-quiz-item]"));
  const filterEmpty = document.getElementById("quiz-filter-empty");

  function applyQuizFilter() {
    if (!filterInput || quizItems.length === 0) return;
    const terms = filterInput.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let visibleCount = 0;

    quizItems.forEach((row) => {
      const hay = row.getAttribute("data-search") || "";
      const match = terms.every((t) => hay.includes(t));
      row.hidden = !match;
      if (match) visibleCount += 1;
    });

    if (filterEmpty) {
      filterEmpty.hidden = visibleCount > 0;
    }
  }

  filterInput?.addEventListener("input", applyQuizFilter);

  document.addEventListener("click", (ev) => {
    const tagBtn = ev.target.closest("[data-quick-tag]");
    if (!tagBtn || !filterInput) return;
    const tag = tagBtn.getAttribute("data-quick-tag") || "";
    if (filterInput.value.trim().toLowerCase() === tag.toLowerCase()) {
      filterInput.value = "";
    } else {
      filterInput.value = tag;
    }
    applyQuizFilter();
  });

  // 4. Copy buttons (filenames & LLM prompts)
  document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-copy]");
    if (!btn) return;
    const text = btn.getAttribute("data-copy") || "";
    try {
      await navigator.clipboard.writeText(text);
      const orig = btn.textContent;
      btn.textContent = "Copied!";
      btn.classList.add("copied");
      setTimeout(() => {
        btn.textContent = orig;
        btn.classList.remove("copied");
      }, 1500);
    } catch {
      window.prompt("Select to copy:", text);
    }
  });

  // 5. Sortable tables on the Analytics page
  document.querySelectorAll("table.data-table th[data-sort]").forEach((th) => {
    let ascending = false;
    th.addEventListener("click", () => {
      const table = th.closest("table");
      const tbody = table?.querySelector("tbody");
      if (!tbody) return;
      const headers = Array.from(th.parentElement.children);
      const idx = headers.indexOf(th);
      const type = th.getAttribute("data-sort") || "text";
      const rows = Array.from(tbody.querySelectorAll("tr"));

      rows.sort((a, b) => {
        const va = (a.children[idx]?.getAttribute("data-val") ?? a.children[idx]?.textContent ?? "").trim();
        const vb = (b.children[idx]?.getAttribute("data-val") ?? b.children[idx]?.textContent ?? "").trim();
        if (type === "num") {
          const na = parseFloat(va);
          const nb = parseFloat(vb);
          const fa = Number.isNaN(na) ? -Infinity : na;
          const fb = Number.isNaN(nb) ? -Infinity : nb;
          return ascending ? fa - fb : fb - fa;
        }
        return ascending ? va.localeCompare(vb, "en") : vb.localeCompare(va, "en");
      });

      headers.forEach((h) => h.removeAttribute("data-sort-dir"));
      th.setAttribute("data-sort-dir", ascending ? "asc" : "desc");

      ascending = !ascending;
      rows.forEach((r) => tbody.appendChild(r));
    });
  });

  // 6. Exam controller (2s local draft autosave + folder sync + countdown + shortcuts)
  const form = document.getElementById("exam-form");
  if (!form) return;

  let sessionId = form.getAttribute("data-session-id") || "";
  const timeMinRaw = form.getAttribute("data-time-min");
  const timeLimitS = timeMinRaw ? parseInt(timeMinRaw, 10) * 60 : null;
  let durationS = parseInt(form.getAttribute("data-duration-s") || "0", 10) || 0;
  let overtimeS = parseInt(form.getAttribute("data-overtime-s") || "0", 10) || 0;

  const statusEl = document.getElementById("save-status");
  const timerEl = document.getElementById("exam-timer");
  const progressFillEl = document.getElementById("exam-progress-fill");
  const expiredNoticeEl = document.getElementById("time-expired-notice");
  const conflictEl = document.getElementById("conflict-warning");
  const btnSaveDisk = document.getElementById("btn-save-disk");
  const btnSubmit = document.getElementById("btn-submit-exam");

  let draftTimer = null;
  let dirtyLocal = false;
  let dirtyDisk = false;
  let isSaving = false;
  let submitted = false;

  function formatDuration(sec) {
    const abs = Math.max(0, Math.floor(sec));
    const m = Math.floor(abs / 60);
    const s = abs % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function collectPayload() {
    const cards = Array.from(form.querySelectorAll(".question-card"));
    const answers = cards.map((card) => {
      const answerId = card.getAttribute("data-answer-id") || "";
      const type = card.getAttribute("data-type") || "free";
      const reportReason = card.querySelector("[data-report-reason]")?.value || null;
      const reportComment = card.querySelector("[data-report-comment]")?.value || null;

      if (type === "mc") {
        const selected = Array.from(card.querySelectorAll("input[data-mc-opt]:checked")).map(
          (el) => el.value
        );
        const guessed = Boolean(card.querySelector("input[data-guessed]")?.checked);
        return {
          answer_id: answerId,
          selected,
          guessed,
          reported_reason: reportReason,
          reported_comment: reportComment,
        };
      }

      const answerText = card.querySelector("textarea[data-freetext]")?.value ?? "";
      return {
        answer_id: answerId,
        answer_text: answerText,
        reported_reason: reportReason,
        reported_comment: reportComment,
      };
    });

    return {
      answers,
      duration_s: durationS,
      overtime_s: overtimeS > 0 ? overtimeS : 0,
    };
  }

  function updateNavStatus() {
    const cards = Array.from(form.querySelectorAll(".question-card"));
    let totalAnswered = 0;

    cards.forEach((card) => {
      const num = card.getAttribute("data-num");
      const type = card.getAttribute("data-type");
      const navBtn = document.querySelector(`.question-nav-btn[data-num="${num}"]`);
      if (!navBtn) return;

      let hasAnswer = false;
      if (type === "mc") {
        hasAnswer = card.querySelectorAll("input[data-mc-opt]:checked").length > 0;
      } else {
        const val = card.querySelector("textarea[data-freetext]")?.value || "";
        hasAnswer = val.trim().length > 0;
      }

      const reported = (card.querySelector("[data-report-comment]")?.value || "").trim().length > 0;
      navBtn.classList.toggle("answered", hasAnswer);
      navBtn.classList.toggle("reported", reported);
      if (hasAnswer) totalAnswered += 1;
    });

    const counter = document.getElementById("progress-counter");
    if (counter) {
      counter.textContent = `${totalAnswered} / ${cards.length} answered`;
    }
    if (progressFillEl) {
      const pct = cards.length > 0 ? Math.round((totalAnswered / cards.length) * 100) : 0;
      progressFillEl.style.width = `${pct}%`;
    }
    return { totalAnswered, total: cards.length };
  }

  // Highlight active question in the sidebar navigator while scrolling
  const questionCards = Array.from(form.querySelectorAll(".question-card"));
  if ("IntersectionObserver" in window && questionCards.length > 0) {
    const navButtons = Array.from(document.querySelectorAll(".question-nav-btn"));
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible.length === 0) return;
        const activeNum = visible[0].target.getAttribute("data-num");
        navButtons.forEach((b) => {
          b.classList.toggle("current", b.getAttribute("data-num") === activeNum);
        });
      },
      { rootMargin: "-10% 0px -65% 0px", threshold: 0.05 }
    );
    questionCards.forEach((card) => observer.observe(card));
  }

  function setStatus(text) {
    if (statusEl) statusEl.textContent = text;
  }

  async function sendSave(target) {
    if (submitted || isSaving) return;
    isSaving = true;
    const endpoint =
      target === "disk"
        ? `/api/session/${encodeURIComponent(sessionId)}/save`
        : `/api/session/${encodeURIComponent(sessionId)}/draft`;

    try {
      const resp = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectPayload()),
      });
      if (!resp.ok) {
        setStatus("Error saving – please try again.");
        return;
      }
      const data = await resp.json();
      if (data.conflict && data.warning) {
        if (conflictEl) {
          conflictEl.textContent = data.warning;
          conflictEl.hidden = false;
        }
        if (data.session_id && data.session_id !== sessionId) {
          sessionId = data.session_id;
          form.setAttribute("data-session-id", sessionId);
          window.history.replaceState({}, "", `/session/${encodeURIComponent(sessionId)}`);
        }
      }
      if (target === "disk") {
        dirtyLocal = false;
        dirtyDisk = false;
        setStatus(`Saved to folder (${data.saved_at})`);
      } else {
        dirtyLocal = false;
        setStatus(`Draft cached locally (${data.saved_at})`);
      }
    } catch {
      setStatus("Connection to local server lost.");
    } finally {
      isSaving = false;
    }
  }

  function scheduleDraftSave() {
    dirtyLocal = true;
    dirtyDisk = true;
    updateNavStatus();
    setStatus("Unsaved changes …");
    if (draftTimer) clearTimeout(draftTimer);
    draftTimer = setTimeout(() => {
      if (dirtyLocal) sendSave("local");
    }, 2000);
  }

  // Input events: 2s local draft, blur/MC saved straight to folder
  form.addEventListener("input", scheduleDraftSave);

  form.addEventListener("change", (ev) => {
    const target = ev.target;
    if (target.matches("input[data-mc-opt], input[data-guessed]")) {
      dirtyDisk = true;
      updateNavStatus();
      sendSave("disk");
    }
  });

  form.querySelectorAll("textarea[data-freetext], input[data-report-comment]").forEach((el) => {
    el.addEventListener("blur", () => {
      if (dirtyDisk) sendSave("disk");
    });
  });

  // Periodic 60s folder sync if changes are pending
  setInterval(() => {
    if (dirtyDisk && !submitted) {
      sendSave("disk");
    }
  }, 60000);

  // Manual save & submit buttons (sidebar + top bar + bottom bar)
  btnSaveDisk?.addEventListener("click", () => sendSave("disk"));
  document.querySelectorAll('[data-action="save-disk"]').forEach((el) => {
    el.addEventListener("click", () => sendSave("disk"));
  });
  document.querySelectorAll('[data-action="submit-exam"]').forEach((el) => {
    el.addEventListener("click", () => btnSubmit?.click());
  });

  // Countdown / elapsed timer (1s tick)
  function updateTimerDisplay() {
    if (!timerEl) return;
    if (timeLimitS !== null) {
      const remaining = timeLimitS - durationS;
      if (remaining >= 0) {
        timerEl.textContent = formatDuration(remaining);
        timerEl.classList.remove("overtime");
      } else {
        overtimeS = Math.abs(remaining);
        timerEl.textContent = `+${formatDuration(overtimeS)}`;
        timerEl.classList.add("overtime");
        if (expiredNoticeEl) expiredNoticeEl.hidden = false;
      }
    } else {
      timerEl.textContent = formatDuration(durationS);
    }
  }

  updateTimerDisplay();
  updateNavStatus();

  setInterval(() => {
    if (submitted || document.hidden) return;
    durationS += 1;
    updateTimerDisplay();
  }, 1000);

  // Keyboard shortcuts (Cmd/Ctrl+S save, 1-9 for visible MC question)
  document.addEventListener("keydown", (ev) => {
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "s") {
      ev.preventDefault();
      sendSave("disk");
      return;
    }

    const active = document.activeElement;
    if (active && (active.tagName === "TEXTAREA" || active.tagName === "INPUT" || active.tagName === "SELECT")) {
      return;
    }
    if (ev.key >= "1" && ev.key <= "9") {
      const visible = Array.from(form.querySelectorAll('.question-card[data-type="mc"]')).find((el) => {
        const rect = el.getBoundingClientRect();
        return rect.top >= 40 && rect.top < window.innerHeight * 0.65;
      });
      if (visible) {
        const opts = visible.querySelectorAll("input[data-mc-opt]");
        const idx = parseInt(ev.key, 10) - 1;
        if (opts[idx]) {
          opts[idx].click();
        }
      }
    }
  });

  // Submit exam
  btnSubmit?.addEventListener("click", async () => {
    const { totalAnswered, total } = updateNavStatus();
    const unanswered = total - totalAnswered;
    const confirmMsg =
      unanswered > 0
        ? `You still have ${unanswered} unanswered question(s). Submit exam anyway?`
        : "Submit exam now? Your answers will become read-only.";

    if (!window.confirm(confirmMsg)) return;

    submitted = true;
    btnSubmit.disabled = true;
    setStatus("Submitting exam …");

    try {
      const resp = await fetch(`/api/session/${encodeURIComponent(sessionId)}/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectPayload()),
      });
      if (!resp.ok) {
        submitted = false;
        btnSubmit.disabled = false;
        setStatus("Submission failed – please try again.");
        return;
      }
      const data = await resp.json();
      window.location.href = data.redirect || `/session/${encodeURIComponent(sessionId)}`;
    } catch {
      submitted = false;
      btnSubmit.disabled = false;
      setStatus("Connection failed.");
    }
  });
})();
