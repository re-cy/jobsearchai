  /* REN-577 (f): the setup's and the profile card's code is not in this page. The server serves web/scripts/profile.js,
     web/scripts/setup.js and web/styles/setup.css as files of their own, and this part loads them the first time one of
     those places is shown: the setup (a first start, or a start over) or Your search (the card).
     Each file calls JOBSEARCHAI_LATE with its name and one function, which is given what the page shares with it (lateShare)
     and gives back what the page and the file after it may call. Nothing of them runs before that. */
  var LATE_CSS = "styles/setup.css";
  var LATE_JS = ["scripts/profile.js", "scripts/setup.js"];
  var late = { made: null, going: null, failed: false, asked: false };
  /* each of the three files puts its one function into window.JOBSEARCHAI_PARTS under its name, making that table itself, so
     that it can be read before or after this part (the demo and bin/review.py hold the files in the page itself) */
  function lateMade() { return window.JOBSEARCHAI_PARTS || {}; }

  /* the profile's text as it is stored, drawn lightly: escaped first, so no markup of its own ever reaches the page; then headings, bold, italic, code, list lines and tables, and nothing more */
  function mdInline(s) {
    return s.replace(/`([^`]+)`|\*\*(.+?)\*\*|\*([^*\s](?:[^*]*[^*\s])?)\*/g, function (all, code, bold, slant) {
      return code !== undefined ? "<code>" + code + "</code>" : bold !== undefined ? "<b>" + mdInline(bold) + "</b>" : "<i>" + mdInline(slant) + "</i>";
    });
  }
  function mdTable(lines) {
    var out = [], head = /^\|[\s:|-]+$/.test(lines[1] || "");
    lines.forEach(function (x, i) {
      if (/^\|[\s:|-]+$/.test(x)) return;
      var tag = head && !i ? "th" : "td";
      out.push("<tr>" + x.trim().replace(/^\||\|$/g, "").split("|").map(function (c) { return "<" + tag + ">" + mdInline(c.trim()) + "</" + tag + ">"; }).join("") + "</tr>");
    });
    return '<table class="md-table">' + out.join("") + "</table>";
  }
  /* a wrapped line goes on with its paragraph or its list line, as the text means it: bold and italic run over such an end */
  function mdLight(text) {
    var out = [], table = [], block = null, done = function () {
      if (block) out.push("<p" + block[0] + mdInline(block[1]) + block[2] + "</p>");
      if (table.length) out.push(mdTable(table));
      block = null;
      table = [];
    };
    esc(text).split("\n").forEach(function (x) {
      var line = /^\|/.test(x), head = /^#{2,3} (.*)$/.exec(x), item = /^(\s*)(-|\d+\.) (.*)$/.exec(x);
      if (head || item || !x.trim() || line === !table.length) done();
      if (line) table.push(x);
      else if (head) { block = [' class="md-head"><b>', head[1], "</b>"]; done(); }
      else if (item) block = [' class="md-item"><span class="md-mark">' + item[1] + (item[2] === "-" ? "\u2022" : item[2]) + "</span><span>", item[3], "</span>"];
      else if (x.trim()) { block = block || [">", "", ""]; block[1] += " " + x.trim(); }
    });
    done();
    return out.join("");
  }
  function mdLines(text, wide) { return text.split("\n").reduce(function (n, x) { return n + Math.ceil(x.length / wide); }, 0); }

  function lateShare() {
    /* every name the two files take from this page, in one place; the two that change while the page runs are read
       through a function, so that a file never holds an old value of them */
    return { api: api, esc: esc, state: state, render: render, sayOut: sayOut, askSay: askSay, focusKey: focusKey,
             drawOnce: drawOnce, berlinParts: berlinParts, pollRuns: pollRuns, pollHealth: pollHealth, messageFor: messageFor,
             explainWrite: explainWrite, goView: goView, fire: fire, addBtn: addBtn, runBtn: runBtn,
             sweepButtonDraw: sweepButtonDraw, sweepButtonState: sweepButtonState, apiKeyReason: apiKeyReason,
             foldDraw: foldDraw, nothingListed: nothingListed, settingsCardHtml: settingsCardHtml, settingsOpen: settingsOpen, settingsSentence: settingsSentence,
             searchOpen: searchOpen, searchSums: searchSums, searchFoldDraw: searchFoldDraw, whatView: whatView,
             whatTextEl: whatTextEl, whatDraw: whatDraw, whatPut: whatPut, workPut: workPut, workCopy: workCopy,
             openWhat: openWhat, setupHold: setupHold, timetableFromStored: timetableFromStored, timetableValue: timetableValue,
             timetableFault: timetableFault, timetableDayTexts: timetableDayTexts, timetableSummary: timetableSummary,
             mdLight: mdLight, mdLines: mdLines, TEXTS: TEXTS, t: t, viewNow: function () { return viewShown; }, runsNow: function () { return lastRuns || []; } };
  }

  function lateTag(kind, name, at) {
    return new Promise(function (ok, no) {
      var el = document.createElement(kind);
      el.onload = function () { ok(); };
      el.onerror = function () { no(new Error(name)); };
      if (kind === "link") { el.rel = "stylesheet"; el.href = at; } else { el.src = at; }
      document.head.appendChild(el);
    });
  }
  /* the files once, in their order; the page's own version goes with each, so that no browser serves an older copy */
  function lateLoad() {
    if (late.made) return Promise.resolve(late.made);
    if (late.going) return late.going;
    var v = "?v=" + encodeURIComponent(PAGE_VERSION);
    /* already registered: the parts stand in this page itself (bin/review.py's stand-in page for the looks) */
    var here = LATE_JS.every(function (name) { return !!lateMade()[name]; });
    late.going = (here ? Promise.resolve() : lateTag("link", LATE_CSS, LATE_CSS + v).then(function () {
      return LATE_JS.reduce(function (before, name) { return before.then(function () { return lateTag("script", name, name + v); }); }, Promise.resolve());
    })).then(function () {
      var share = lateShare();
      LATE_JS.forEach(function (name) {
        var make = lateMade()[name];
        if (!make) throw new Error(name);
        Object.assign(share, make(share) || {});
      });
      late.made = share;
      late.going = null;
      return share;
    }).catch(function (err) {            /* a file that did not load, and one whose own function threw (the reviewer) */
      late.going = null;
      late.failed = true;
      lateFailedDraw();
      throw err;
    });
    return late.going;
  }
  /* a place that waits for them says so, and says it once they cannot be had */
  function lateFailedDraw() {
    ["setup", "judge-body"].forEach(function (id) {
      var el = document.getElementById(id);
      if (el && !late.made && late.failed && (id === "setup" ? !el.hidden : el.innerHTML.indexOf(TEXTS.lateLoading) >= 0 || !el.innerHTML))
        drawOnce(el, '<p class="say" data-tone="warn">' + esc(TEXTS.lateFailed) + '</p><div class="what-acts"><button type="button" class="act primary" id="late-reload">' + TEXTS.reloadButton + "</button></div>");
    });
  }
  function lateWaiting(id) {
    var el = document.getElementById(id);
    if (el && !late.made && !el.innerHTML) drawOnce(el, '<p class="view-lead">' + esc(TEXTS.lateLoading) + "</p>");
  }
  /* `fn` once the files are there; nothing is drawn twice while they load */
  function lateDo(id, fn) {
    lateWaiting(id);
    return lateLoad().then(fn, function () { /* lateFailedDraw said it */ });
  }

  /* the setup's own state, read here so that the page knows before the files are loaded whether it shows the setup at all
     (REN-577 (a), (c)); setup.js reads it again from then on */
  function setupFirstRead() {
    late.asked = true;
    return api("/api/setup").then(function (d) {
      setupHold(d);
      if (state.ready && !state.docs.length) render();      /* the entries were there first: the empty list's words follow this */
      if (state.setupOpen) lateDo("setup", function (L) { L.setupTake(d); L.setupAsk(); });
    }, function () { /* the entries' poll reports a server that cannot be reached */ });
  }
  /* what the page itself does with that state: the band and, while this is a first start, the page as the setup alone */
  function setupHold(d) {
    var open = !!d && d.open === true, first = !!d && d.firstStart === true;
    state.setupOpen = open;
    state.firstStart = first;
    state.listed = d && d.listed;
    state.sweepEnded = d && d.sweepEnded;
    runBtn.dataset.held = String(open);
    addBtn.disabled = open;
    document.body.classList.toggle("setup-only", first);
    document.getElementById("masthead-setup").hidden = !first;
    document.getElementById("setup-band").hidden = !open || first;        /* why the two buttons are held, after a start over */
    document.getElementById("setup-band").textContent = open && !first ? (d.swept ? TEXTS.setupBandProfile : TEXTS.setupBandFirst) : "";
    document.getElementById("setup").hidden = !(open && viewShown === "list");
    if (first) routeView();                     /* a # route in the address is ignored while the setup is all there is */
    sweepButtonDraw(lastRuns);
  }

  /* after routeView: what a view entered reads. The setup's state at the start and with the Job list; the card
     once its file is there (REN-577 (f)) */
  function firstViews() {
    var v = viewShown, was = firstViews.was;
    if (v === was) return;
    firstViews.was = v;
    if (!late.asked) setupFirstRead();
    else if (!was || v === "list") lateOrAsk();
    if (v === "search") lateDo("judge-body", function (L) { L.judgeAsk(); });
    if (late.made) late.made.drawNew();
  }
  function lateOrAsk() {
    if (late.made) return late.made.setupAsk();
    return state.setupOpen ? lateDo("setup", function (L) { L.setupAsk(); }) : setupFirstRead();
  }

  document.addEventListener("click", function (e) {
    if (e.target && e.target.id === "late-reload") location.reload();
  });
