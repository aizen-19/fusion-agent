(function () {
  "use strict";
  // The token lives only in this variable: not in storage, not in the URL.
  var token = "";
  var sessionId = null;
  var busy = false;

  var $ = function (id) { return document.getElementById(id); };
  var logEl = $("log");

  // Shows **bold** and "* " / "- " bullets by building elements one by one.
  // Every piece of text goes in as a text node, so nothing in a reply can become markup.
  function render(div, text) {
    text.split("\n").forEach(function (line, i) {
      if (i > 0) { div.appendChild(document.createTextNode("\n")); }
      var bullet = /^\s*[*-]\s+/.exec(line);
      if (bullet) {
        div.appendChild(document.createTextNode("\u2022 "));
        line = line.slice(bullet[0].length);
      }
      line.split(/(\*\*[^*]+\*\*)/).forEach(function (part) {
        if (part.length > 4 && part.slice(0, 2) === "**" && part.slice(-2) === "**") {
          var strong = document.createElement("strong");
          strong.textContent = part.slice(2, -2);
          div.appendChild(strong);
        } else if (part) {
          div.appendChild(document.createTextNode(part));
        }
      });
    });
  }

  function add(kind, text, meta) {
    var div = document.createElement("div");
    div.className = "msg " + kind;
    render(div, text);
    [].concat(meta || []).forEach(function (line) {
      if (!line) { return; }
      var m = document.createElement("div");
      m.className = "meta";
      m.textContent = line;   // plain text only, like everything else on this page
      div.appendChild(m);
    });
    logEl.appendChild(div);
    logEl.scrollTop = logEl.scrollHeight;
    return div;
  }

  // A proposed change: shows exactly what will be sent and waits for a person's click.
  function offerAction(pending) {
    var card = document.createElement("div");
    card.className = "msg bot action";
    var title = document.createElement("strong");
    title.textContent = "Please review before sending";
    var what = document.createElement("div");
    what.textContent = pending.summary;
    var row = document.createElement("div");
    row.className = "row";
    var yes = document.createElement("button");
    yes.type = "button"; yes.textContent = "Confirm and send";
    var no = document.createElement("button");
    no.type = "button"; no.className = "secondary"; no.textContent = "Cancel";
    row.appendChild(yes); row.appendChild(no);
    [title, what, row].forEach(function (n) { card.appendChild(n); });
    logEl.appendChild(card);
    logEl.scrollTop = logEl.scrollHeight;

    function decide(path) {
      yes.disabled = true; no.disabled = true; // one click, one decision
      return fetch(path, { method: "POST", headers: headers(),
                           body: JSON.stringify({ session_id: sessionId, action_id: pending.id }) })
        .then(function (r) { return r.json().catch(function () { return {}; }); })
        .then(function (d) {
          row.remove();
          add(d.ok === false || d.error ? "bot err" : "bot", d.message || "Something went wrong.");
        })
        .catch(function () {
          row.remove();
          add("bot err", "Couldn't reach the assistant. Check Fusion before trying again.");
        });
    }
    yes.addEventListener("click", function () { decide("/api/confirm"); });
    no.addEventListener("click", function () { decide("/api/cancel"); });
  }

  function headers() {
    return { "Content-Type": "application/json", "Authorization": "Token " + token };
  }

  function signOut() {
    token = ""; sessionId = null;
    logEl.textContent = "";
    $("chat").hidden = true;
    $("signout").hidden = true;
    $("signin").hidden = false;
    $("token").value = "";
  }

  fetch("/healthz").then(function (r) { return r.json(); }).then(function (d) {
    if (d.actions) {
      $("hint").textContent = "Demo mode: the assistant can prepare a course drop request, but "
        + "nothing is sent until you press Confirm. It can't look up other people.";
    }
  }).catch(function () {});

  $("signin").addEventListener("submit", function (e) {
    e.preventDefault();
    token = $("token").value.trim();
    $("token").value = "";
    if (!token) { return; }
    $("signin").hidden = true;
    $("chat").hidden = false;
    $("signout").hidden = false;
    add("bot", "Hi! Ask me about your credits, profile or notifications.");
    $("q").focus();
  });

  // Example questions: a click fills the box and sends it, exactly like typing.
  var EXAMPLES = [
    "What can you help me with?",
    "How many credits have I earned?",
    "Which courses have I completed?",
    "What is my CGPA?",
    "What was my SPI in each semester?",
    "Which courses am I registered for?",
    "What is the status of my drop requests?",
    "When does registration open?",
    "What do I need to graduate?",
    "What SPI do I need to reach a CGPA of 8?",
    "How many unread notifications do I have?"
  ];
  var chips = $("chips");
  EXAMPLES.forEach(function (text) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "chip"; b.textContent = text;
    b.addEventListener("click", function () {
      if (busy) { return; }
      $("q").value = text;
      $("ask").requestSubmit();
    });
    chips.appendChild(b);
  });

  $("signout").addEventListener("click", signOut);

  $("new").addEventListener("click", function () {
    if (sessionId) {
      fetch("/api/reset", { method: "POST", headers: headers(),
                            body: JSON.stringify({ session_id: sessionId }) })
        .catch(function () {});
    }
    sessionId = null;
    logEl.textContent = "";
    add("bot", "New chat. What would you like to know?");
  });

  $("ask").addEventListener("submit", function (e) {
    e.preventDefault();
    if (busy) { return; }
    var q = $("q").value.trim();
    if (!q) { return; }
    $("q").value = "";
    add("me", q);
    var waiting = add("bot", "Thinking…");
    busy = true; $("send").disabled = true;

    fetch("/api/chat", { method: "POST", headers: headers(),
                         body: JSON.stringify({ message: q, session_id: sessionId }) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          return { status: r.status, data: data };
        });
      })
      .then(function (res) {
        waiting.remove();
        if (res.status === 200) {
          sessionId = res.data.session_id;
          var used = (res.data.tools_used || []).join(", ");
          add("bot", res.data.reply, [used ? "Looked up: " + used : "", res.data.notice || ""]);
          if (res.data.pending) { offerAction(res.data.pending); }
        } else if (res.status === 429) {
          add("bot err", res.data.message || "Please slow down.");
        } else {
          add("bot err", res.data.message || "That didn't work. Please try again.");
        }
      })
      .catch(function () {
        waiting.remove();
        add("bot err", "Couldn't reach the assistant. Check your connection.");
      })
      .then(function () { busy = false; $("send").disabled = false; $("q").focus(); });
  });
})();
