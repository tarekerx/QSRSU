/* Behaviour for the QSRSU question archive.
 *
 * Kept in its own file instead of an inline <script> for the same reasons:
 * the browser caches it independently of the HTML, the template stays
 * structure-only, and the behaviour is easier to find and test on its own.
 */

(function () {
  "use strict";

  var grid = document.getElementById("grid");
  var overlay = document.getElementById("overlay");
  var dialog = document.getElementById("dialog");
  var closeBtn = document.getElementById("close");
  var prevBtn = document.getElementById("prev-btn");
  var nextBtn = document.getElementById("next-btn");
  var navBar = document.getElementById("nav-bar");
  var navPos = document.getElementById("nav-pos");
  var imageEl = document.getElementById("q-image");
  var imageFallback = document.getElementById("image-fallback");
  var qText = document.getElementById("q-text");
  var qOptions = document.getElementById("q-options");
  var answerZone = document.getElementById("answer-zone");
  var empty = document.getElementById("empty");
  var clockEl = document.getElementById("riyadh-clock");
  var editionDateEl = document.getElementById("edition-date");
  var refreshBtn = document.getElementById("refresh-btn");
  var questionCount = document.getElementById("question-count");

  // Same media query as the CSS block above.
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  var LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";

  // The only math delimiters the archive accepts: `$$...$$` display math and
  // `$...$` inline math. KaTeX parses text nodes only inside those delimiters,
  // so a backslash command written outside them stays literal text and is
  // never executed as math — matching the content contract.
  var MATH_DELIMITERS = [
    { left: "$$", right: "$$", display: true },
    { left: "$", right: "$", display: false }
  ];

  function renderMath(container) {
    // The KaTeX scripts are deferred; if they never load (offline), the
    // stored text simply keeps its $...$ delimiters instead of disappearing.
    if (typeof window.renderMathInElement !== "function") return;

    try {
      window.renderMathInElement(container, {
        delimiters: MATH_DELIMITERS,
        throwOnError: false,
        // Tolerate unknown commands instead of failing the whole panel; the
        // question itself must always stay readable.
        strict: false
      });
    } catch (error) {
      console.error("Math rendering failed", error);
    }
  }

  // `lastFocused` lets us put keyboard focus back on the card that opened the
  // modal. `session` invalidates stale async work: it is bumped on every open
  // and close, so a fetch or reveal timer from a previous modal does nothing.
  var lastFocused = null;
  var session = 0;
  var closing = false;
  // Id currently shown in the dialog; prev/next move along the grid's order.
  var currentId = null;

  // ---------------------------------------------------------------------
  // Riyadh clock + edition date
  // ---------------------------------------------------------------------
  // `Intl.DateTimeFormat` takes a real instant (a Date) plus an explicit IANA
  // `timeZone`, and renders that instant in the requested zone. The formatter
  // does the conversion, so the output is the same whether the page is opened
  // in Riyadh, London, or New York — the browser's own zone is never used.
  // Asia/Riyadh is UTC+3 all year (Saudi Arabia has no DST).
  //
  // Why not render the clock on the server? A server-side timestamp is
  // computed once per request and then frozen in the HTML; it would stop at
  // the value from page load. It would also depend on the server's clock and
  // zone. A live clock has to tick in the browser.
  var timeFormatter = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Riyadh",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit"
  });

  // en-US gives the requested "Sunday, November 29, 2026" order; the CSS
  // uppercases the whole line.
  var dateFormatter = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Riyadh",
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric"
  });

  var lastEditionDate = "";

  function updateRiyadhClock() {
    var now = new Date();
    clockEl.textContent = timeFormatter.format(now);

    // The date changes only at midnight, so only touch the DOM when it does.
    var editionDate = dateFormatter.format(now);
    if (editionDate !== lastEditionDate) {
      editionDateEl.textContent = editionDate;
      lastEditionDate = editionDate;
    }
  }

  updateRiyadhClock();
  window.setInterval(updateRiyadhClock, 1000);

  function formatId(id) {
    return "Q" + String(id).padStart(2, "0");
  }

  function showImage(id) {
    imageFallback.hidden = true;
    imageEl.hidden = false;
    imageEl.alt = formatId(id) + " image";
    imageEl.src = "/api/images/" + id;
    // The endpoint returns 404 for a missing file; swap in a placeholder
    // instead of leaving a broken-image icon.
    imageEl.onerror = function () {
      imageEl.hidden = true;
      imageFallback.hidden = false;
    };
  }

  function renderOptions(options) {
    qOptions.replaceChildren();
    options.forEach(function (text, index) {
      var li = document.createElement("li");

      var letter = document.createElement("span");
      letter.className = "opt-letter";
      letter.textContent = (LETTERS[index] || String(index + 1)) + ")";

      var body = document.createElement("span");
      // textContent, never innerHTML: the transcribed text is untrusted.
      body.textContent = text;

      li.appendChild(letter);
      li.appendChild(body);
      qOptions.appendChild(li);
    });

    // Options frequently contain formulas, e.g. "$x = \\frac{3}{4}$".
    renderMath(qOptions);
  }

  function renderRevealButton(data) {
    // Start clean: the right pane contains ONLY the button.
    answerZone.replaceChildren();

    var button = document.createElement("button");
    button.type = "button";
    button.className = "reveal-btn";
    button.textContent = "Reveal Answer";
    button.addEventListener("click", function () {
      revealAnswer(button, data, session);
    });

    answerZone.appendChild(button);
  }

  function buildAnswer(data) {
    var wrapper = document.createElement("div");
    wrapper.className = "answer";

    var verdict = document.createElement("div");
    verdict.className = "verdict";

    var emoji = document.createElement("span");
    emoji.textContent = data.is_correct ? "✅" : "❌";
    emoji.setAttribute("aria-hidden", "true");

    var label = document.createElement("span");
    label.className = "verdict-label";
    label.textContent = data.is_correct
      ? "Answer available"
      : "No answer recorded";

    verdict.appendChild(emoji);
    verdict.appendChild(label);

    var correctHeading = document.createElement("h3");
    correctHeading.textContent = "Correct answer";

    var correctValue = document.createElement("p");
    correctValue.className = "correct-answer";
    correctValue.textContent = data.correct_answer || "—";

    var explanationHeading = document.createElement("h3");
    explanationHeading.textContent = "Explanation";

    var explanation = document.createElement("p");
    explanation.className = "explanation";
    explanation.textContent = data.explanation || "—";

    wrapper.appendChild(verdict);
    wrapper.appendChild(correctHeading);
    wrapper.appendChild(correctValue);
    wrapper.appendChild(explanationHeading);
    wrapper.appendChild(explanation);

    // Answers and explanations are model-written math, so they carry LaTeX.
    renderMath(wrapper);
    return wrapper;
  }

  function revealAnswer(button, data, token) {
    function showAnswer() {
      // The modal was closed (or another card opened) while we waited.
      if (token !== session) return;

      button.remove();
      var answer = buildAnswer(data);
      answerZone.appendChild(answer);

      // Force one reflow so the browser commits the start state
      // (opacity 0, translateY 6px) before the class change. Without this the
      // element can appear fully visible with no transition.
      void answer.offsetWidth;
      answer.classList.add("is-visible");
    }

    // Reduced motion: no fade sequence, just swap instantly.
    if (reduceMotion.matches) {
      showAnswer();
      return;
    }

    // 1) Fade the button out (.15s).
    button.classList.add("is-leaving");

    // 2) After it is gone, fade the answer in (.2s). `transitionend` fires
    //    when the opacity transition ends; the timeout is a fallback in case
    //    the event is missed (for example when the tab is backgrounded).
    var finished = false;
    function onEnd(event) {
      if (event.propertyName !== "opacity") return;
      finished = true;
      button.removeEventListener("transitionend", onEnd);
      showAnswer();
    }
    button.addEventListener("transitionend", onEnd);
    window.setTimeout(function () {
      if (finished) return;
      button.removeEventListener("transitionend", onEnd);
      showAnswer();
    }, 200);
  }

  // The grid is server-rendered, so it doubles as the ordered list of ids:
  // prev/next just walk that array and reuse the same /api/questions/{id}
  // endpoint. No new route and no extra request beyond the question itself.
  function questionIds() {
    var ids = [];
    var cards = grid.querySelectorAll(".card");
    for (var i = 0; i < cards.length; i += 1) {
      ids.push(Number(cards[i].dataset.id));
    }
    return ids;
  }

  function updateNav() {
    var ids = questionIds();
    var index = ids.indexOf(currentId);

    navBar.hidden = ids.length < 2;
    navPos.textContent = index === -1 ? "" : index + 1 + " / " + ids.length;
    prevBtn.disabled = index <= 0;
    nextBtn.disabled = index === -1 || index >= ids.length - 1;
  }

  function navigate(step) {
    if (closing) return;

    var ids = questionIds();
    var index = ids.indexOf(currentId);
    if (index === -1) return;

    var target = ids[index + step];
    if (target === undefined) return;
    loadQuestion(target, false);
  }

  function openQuestion(id, card) {
    if (closing) return;

    lastFocused = card;
    loadQuestion(id, true);
  }

  function loadQuestion(id, opening) {
    var token = ++session;
    currentId = id;
    updateNav();
    answerZone.replaceChildren();

    // Local SQLite is fast; fetching first means the modal never opens with
    // an empty/loading right pane. The image URL is set before the overlay is
    // shown, so it starts loading immediately.
    fetch("/api/questions/" + id, { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        // A newer card was clicked, or the modal was closed, while loading.
        if (token !== session) return;

        currentId = Number(data.id);
        showImage(data.id);
        qText.textContent = data.question_text || "No question text recorded.";
        renderMath(qText);
        renderOptions(data.options || []);
        renderRevealButton(data);
        updateNav();
        dialog.setAttribute("aria-label", formatId(data.id));

        // Start a navigated-to question from the top, not where the previous
        // one was scrolled.
        dialog.querySelector(".pane-left").scrollTop = 0;
        answerZone.scrollTop = 0;

        // When moving to another question the modal is already open: do not
        // replay the open animation or steal focus from the nav button.
        if (!opening) return;

        overlay.hidden = false;
        document.body.classList.add("modal-open");

        // Commit the closed state (opacity 0 / scale .96) first, then add the
        // class that starts the open transition.
        void overlay.offsetWidth;
        overlay.classList.add("is-open");

        closeBtn.focus({ preventScroll: true });
      })
      .catch(function (error) {
        if (token !== session) return;
        console.error("Failed to load question", id, error);
        showLoadError();
      });
  }

  function showLoadError() {
    imageEl.hidden = true;
    imageFallback.hidden = false;
    imageFallback.textContent = "No image available";
    qText.textContent = "Could not load this question.";
    qOptions.replaceChildren();
    answerZone.replaceChildren();

    overlay.hidden = false;
    document.body.classList.add("modal-open");
    void overlay.offsetWidth;
    overlay.classList.add("is-open");
    closeBtn.focus({ preventScroll: true });
  }

  function finishClose() {
    overlay.hidden = true;
    overlay.classList.remove("is-open");
    document.body.classList.remove("modal-open");

    // Clear the panes so no question/answer content stays in the DOM while
    // the modal is closed.
    answerZone.replaceChildren();
    qOptions.replaceChildren();
    qText.textContent = "";
    imageEl.removeAttribute("src");
    imageEl.hidden = false;
    imageFallback.hidden = true;
    imageFallback.textContent = "No image available";

    closing = false;
    if (lastFocused && document.contains(lastFocused)) {
      lastFocused.focus({ preventScroll: true });
    }
    lastFocused = null;
  }

  function closeModal() {
    if (overlay.hidden || closing) return;

    closing = true;
    session += 1; // invalidate pending fetches/reveal timers

    // Close: reverse of the open animation (same durations).
    overlay.classList.remove("is-open");

    if (reduceMotion.matches) {
      finishClose();
      return;
    }

    var finished = false;
    function onEnd(event) {
      if (event.target !== overlay || event.propertyName !== "opacity") return;
      finished = true;
      overlay.removeEventListener("transitionend", onEnd);
      finishClose();
    }
    overlay.addEventListener("transitionend", onEnd);
    window.setTimeout(function () {
      if (finished) return;
      overlay.removeEventListener("transitionend", onEnd);
      finishClose();
    }, 260); // .2s backdrop fade + a little headroom
  }

  // ---------------------------------------------------------------------
  // Refresh: re-fetch the list and rebuild only the grid
  // ---------------------------------------------------------------------
  var refreshing = false;

  function buildCard(item) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "card";
    button.dataset.id = item.id;

    var id = document.createElement("span");
    id.className = "card-id";
    id.textContent = formatId(item.id);

    button.appendChild(id);
    return button;
  }

  function renderGrid(items) {
    var fragment = document.createDocumentFragment();
    items.forEach(function (item) {
      fragment.appendChild(buildCard(item));
    });

    // Only the grid and the count change. The modal/backdrop DOM is left
    // completely untouched, so an open modal keeps its state.
    grid.replaceChildren(fragment);
    questionCount.textContent = String(items.length);
    empty.hidden = items.length > 0;
    // A refresh can change the order or the total shown in the nav bar.
    updateNav();
  }

  function refreshGrid() {
    if (refreshing) return;

    refreshing = true;
    refreshBtn.disabled = true;

    fetch("/api/questions", { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (items) {
        renderGrid(items);
      })
      .catch(function (error) {
        // On failure keep the cards that are already on screen.
        console.error("Failed to refresh questions", error);
      })
      .finally(function () {
        refreshing = false;
        refreshBtn.disabled = false;
      });
  }

  // ---------------------------------------------------------------------
  // Events
  // ---------------------------------------------------------------------

  // One delegated listener for every card. Buttons also fire this on Enter
  // and Space, so the grid is keyboard accessible for free.
  grid.addEventListener("click", function (event) {
    var card = event.target.closest(".card");
    if (card) openQuestion(Number(card.dataset.id), card);
  });

  refreshBtn.addEventListener("click", refreshGrid);

  prevBtn.addEventListener("click", function () {
    navigate(-1);
  });

  nextBtn.addEventListener("click", function () {
    navigate(1);
  });

  closeBtn.addEventListener("click", closeModal);

  // Clicking the dark backdrop (not the dialog) closes the modal.
  overlay.addEventListener("click", function (event) {
    if (event.target === overlay) closeModal();
  });

  // Escape closes the modal.
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !overlay.hidden) {
      event.preventDefault();
      closeModal();
    }
  });

  // Show the empty-state note when the database has no questions.
  if (!grid.querySelector(".card")) {
    empty.hidden = false;
  }
})();
