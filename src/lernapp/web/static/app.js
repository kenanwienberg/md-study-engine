(() => {
  // 1. Kopier-Buttons (Dateinamen & Claude-Prompts)
  document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-copy]");
    if (!btn) return;
    const text = btn.getAttribute("data-copy") || "";
    try {
      await navigator.clipboard.writeText(text);
      const orig = btn.textContent;
      btn.textContent = "Kopiert!";
      setTimeout(() => {
        btn.textContent = orig;
      }, 1500);
    } catch {
      window.prompt("Zum Kopieren markieren:", text);
    }
  });

  // 2. Sortierbare Tabellen auf der Auswertungsseite (FA-50)
  document.querySelectorAll("table.data-table th[data-sort]").forEach((th) => {
    let aufsteigend = false;
    th.addEventListener("click", () => {
      const table = th.closest("table");
      const tbody = table?.querySelector("tbody");
      if (!tbody) return;
      const idx = Array.from(th.parentElement.children).indexOf(th);
      const typ = th.getAttribute("data-sort") || "text";
      const rows = Array.from(tbody.querySelectorAll("tr"));

      rows.sort((a, b) => {
        const va = (a.children[idx]?.getAttribute("data-val") ?? a.children[idx]?.textContent ?? "").trim();
        const vb = (b.children[idx]?.getAttribute("data-val") ?? b.children[idx]?.textContent ?? "").trim();
        if (typ === "num") {
          const na = parseFloat(va);
          const nb = parseFloat(vb);
          const fa = Number.isNaN(na) ? -Infinity : na;
          const fb = Number.isNaN(nb) ? -Infinity : nb;
          return aufsteigend ? fa - fb : fb - fa;
        }
        return aufsteigend ? va.localeCompare(vb, "de") : vb.localeCompare(va, "de");
      });

      aufsteigend = !aufsteigend;
      rows.forEach((r) => tbody.appendChild(r));
    });
  });

  // 3. Klausur-Controller (Autosave lokal alle 2s + Drive-Sync + Countdown + Shortcuts)
  const form = document.getElementById("klausur-form");
  if (!form) return;

  let sitzungId = form.getAttribute("data-sitzung-id") || "";
  const zeitMinRaw = form.getAttribute("data-zeit-min");
  const zeitLimitS = zeitMinRaw ? parseInt(zeitMinRaw, 10) * 60 : null;
  let dauerS = parseInt(form.getAttribute("data-dauer-s") || "0", 10) || 0;
  let ueberschrittenS = parseInt(form.getAttribute("data-ueberschritten-s") || "0", 10) || 0;

  const statusEl = document.getElementById("save-status");
  const timerEl = document.getElementById("klausur-timer");
  const zeitHinweisEl = document.getElementById("zeit-abgelaufen-hinweis");
  const konfliktEl = document.getElementById("konflikt-warnung");
  const btnSpeichern = document.getElementById("btn-drive-speichern");
  const btnAbgeben = document.getElementById("btn-abgeben");

  let entwurfTimer = null;
  let dirtyLokal = false;
  let dirtyDrive = false;
  let speichertGerade = false;
  let abgegeben = false;

  function formatDauer(sek) {
    const abs = Math.max(0, Math.floor(sek));
    const m = Math.floor(abs / 60);
    const s = abs % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function sammlePayload() {
    const karten = Array.from(form.querySelectorAll(".frage-card"));
    const antworten = karten.map((card) => {
      const antwortId = card.getAttribute("data-antwort-id") || "";
      const typ = card.getAttribute("data-typ") || "frei";
      const meldeGrund = card.querySelector("[data-melde-grund]")?.value || null;
      const meldeKommentar = card.querySelector("[data-melde-kommentar]")?.value || null;

      if (typ === "mc") {
        const gewaehlt = Array.from(card.querySelectorAll("input[data-mc-opt]:checked")).map(
          (el) => el.value
        );
        const geraten = Boolean(card.querySelector("input[data-geraten]")?.checked);
        return {
          antwort_id: antwortId,
          gewaehlt,
          geraten,
          gemeldet_grund: meldeGrund,
          gemeldet_kommentar: meldeKommentar,
        };
      }

      const antwortText = card.querySelector("textarea[data-freitext]")?.value ?? "";
      return {
        antwort_id: antwortId,
        antwort_text: antwortText,
        gemeldet_grund: meldeGrund,
        gemeldet_kommentar: meldeKommentar,
      };
    });

    return {
      antworten,
      dauer_s: dauerS,
      zeit_ueberschritten_s: ueberschrittenS > 0 ? ueberschrittenS : 0,
    };
  }

  function aktualisiereNavStatus() {
    const karten = Array.from(form.querySelectorAll(".frage-card"));
    let beantwortetGesamt = 0;

    karten.forEach((card) => {
      const nr = card.getAttribute("data-nr");
      const typ = card.getAttribute("data-typ");
      const navBtn = document.querySelector(`.frage-nav-btn[data-nr="${nr}"]`);
      if (!navBtn) return;

      let hatAntwort = false;
      if (typ === "mc") {
        hatAntwort = card.querySelectorAll("input[data-mc-opt]:checked").length > 0;
      } else {
        const val = card.querySelector("textarea[data-freitext]")?.value || "";
        hatAntwort = val.trim().length > 0;
      }

      const gemeldet = (card.querySelector("[data-melde-kommentar]")?.value || "").trim().length > 0;
      navBtn.classList.toggle("beantwortet", hatAntwort);
      navBtn.classList.toggle("gemeldet", gemeldet);
      if (hatAntwort) beantwortetGesamt += 1;
    });

    const zaehler = document.getElementById("fortschritt-zaehler");
    if (zaehler) {
      zaehler.textContent = `${beantwortetGesamt} / ${karten.length} beantwortet`;
    }
    return { beantwortetGesamt, gesamt: karten.length };
  }

  function setStatus(text) {
    if (statusEl) statusEl.textContent = text;
  }

  async function sendeSpeichern(ziel) {
    if (abgegeben || speichertGerade) return;
    speichertGerade = true;
    const endpunkt =
      ziel === "drive"
        ? `/api/sitzung/${encodeURIComponent(sitzungId)}/speichern`
        : `/api/sitzung/${encodeURIComponent(sitzungId)}/entwurf`;

    try {
      const resp = await fetch(endpunkt, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sammlePayload()),
      });
      if (!resp.ok) {
        setStatus("Fehler beim Speichern – bitte erneut versuchen.");
        return;
      }
      const data = await resp.json();
      if (data.konflikt && data.warnung) {
        if (konfliktEl) {
          konfliktEl.textContent = data.warnung;
          konfliktEl.hidden = false;
        }
        if (data.sitzung_id && data.sitzung_id !== sitzungId) {
          sitzungId = data.sitzung_id;
          form.setAttribute("data-sitzung-id", sitzungId);
          window.history.replaceState({}, "", `/sitzung/${encodeURIComponent(sitzungId)}`);
        }
      }
      if (ziel === "drive") {
        dirtyLokal = false;
        dirtyDrive = false;
        setStatus(`In Drive gespeichert (${data.gespeichert_um})`);
      } else {
        dirtyLokal = false;
        setStatus(`Lokal zwischengespeichert (${data.gespeichert_um})`);
      }
    } catch {
      setStatus("Verbindung zum lokalen Server unterbrochen.");
    } finally {
      speichertGerade = false;
    }
  }

  function planeEntwurfSpeichern() {
    dirtyLokal = true;
    dirtyDrive = true;
    aktualisiereNavStatus();
    setStatus("Ungespeicherte Änderungen …");
    if (entwurfTimer) clearTimeout(entwurfTimer);
    entwurfTimer = setTimeout(() => {
      if (dirtyLokal) sendeSpeichern("lokal");
    }, 2000);
  }

  // Eingabe-Events: 2s lokal, blur/MC direkt in Drive
  form.addEventListener("input", planeEntwurfSpeichern);

  form.addEventListener("change", (ev) => {
    const target = ev.target;
    if (target.matches("input[data-mc-opt], input[data-geraten]")) {
      dirtyDrive = true;
      aktualisiereNavStatus();
      sendeSpeichern("drive");
    }
  });

  form.querySelectorAll("textarea[data-freitext], input[data-melde-kommentar]").forEach((el) => {
    el.addEventListener("blur", () => {
      if (dirtyDrive) sendeSpeichern("drive");
    });
  });

  // Alle 60 Sekunden sanfter Drive-Sync, falls Aenderungen anliegen
  setInterval(() => {
    if (dirtyDrive && !abgegeben) {
      sendeSpeichern("drive");
    }
  }, 60000);

  // Manueller Speichern-Button (oben & unten)
  btnSpeichern?.addEventListener("click", () => sendeSpeichern("drive"));
  document.querySelectorAll('[data-action="drive-speichern"]').forEach((el) => {
    el.addEventListener("click", () => sendeSpeichern("drive"));
  });
  document.querySelectorAll('[data-action="abgeben"]').forEach((el) => {
    el.addEventListener("click", () => btnAbgeben?.click());
  });

  // Countdown / Zeitmessung (1s Takt)
  function aktualisiereTimerAnzeige() {
    if (!timerEl) return;
    if (zeitLimitS !== null) {
      const rest = zeitLimitS - dauerS;
      if (rest >= 0) {
        timerEl.textContent = formatDauer(rest);
        timerEl.classList.remove("ueberschritten");
      } else {
        ueberschrittenS = Math.abs(rest);
        timerEl.textContent = `+${formatDauer(ueberschrittenS)}`;
        timerEl.classList.add("ueberschritten");
        if (zeitHinweisEl) zeitHinweisEl.hidden = false;
      }
    } else {
      timerEl.textContent = formatDauer(dauerS);
    }
  }

  aktualisiereTimerAnzeige();
  aktualisiereNavStatus();

  setInterval(() => {
    if (abgegeben || document.hidden) return;
    dauerS += 1;
    aktualisiereTimerAnzeige();
  }, 1000);

  // Tastaturkuerzel (Cmd/Strg+S speichern, 1-9 bei MC-Fokus)
  document.addEventListener("keydown", (ev) => {
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "s") {
      ev.preventDefault();
      sendeSpeichern("drive");
      return;
    }

    const active = document.activeElement;
    if (active && (active.tagName === "TEXTAREA" || active.tagName === "INPUT" || active.tagName === "SELECT")) {
      return;
    }
    if (ev.key >= "1" && ev.key <= "9") {
      const sichtbare = Array.from(form.querySelectorAll('.frage-card[data-typ="mc"]')).find((el) => {
        const rect = el.getBoundingClientRect();
        return rect.top >= 40 && rect.top < window.innerHeight * 0.65;
      });
      if (sichtbare) {
        const opts = sichtbare.querySelectorAll("input[data-mc-opt]");
        const idx = parseInt(ev.key, 10) - 1;
        if (opts[idx]) {
          opts[idx].click();
        }
      }
    }
  });

  // Abgabe
  btnAbgeben?.addEventListener("click", async () => {
    const { beantwortetGesamt, gesamt } = aktualisiereNavStatus();
    const offen = gesamt - beantwortetGesamt;
    const bestaetigung =
      offen > 0
        ? `Du hast noch ${offen} unbeantwortete Frage(n). Klausur trotzdem verbindlich abgeben?`
        : "Klausur jetzt verbindlich abgeben? Danach können die Antworten nicht mehr geändert werden.";

    if (!window.confirm(bestaetigung)) return;

    abgegeben = true;
    btnAbgeben.disabled = true;
    setStatus("Klausur wird abgegeben …");

    try {
      const resp = await fetch(`/api/sitzung/${encodeURIComponent(sitzungId)}/abgeben`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sammlePayload()),
      });
      if (!resp.ok) {
        abgegeben = false;
        btnAbgeben.disabled = false;
        setStatus("Abgabe fehlgeschlagen – bitte erneut versuchen.");
        return;
      }
      const data = await resp.json();
      window.location.href = data.weiterleitung || `/sitzung/${encodeURIComponent(sitzungId)}`;
    } catch {
      abgegeben = false;
      btnAbgeben.disabled = false;
      setStatus("Verbindung fehlgeschlagen.");
    }
  });
})();
