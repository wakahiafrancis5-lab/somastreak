(() => {
  const qs = [...document.querySelectorAll("[data-q]")];
  const bar = document.getElementById("qbar");
  const end = document.getElementById("end");
  const any = (a) => a[Math.floor(Math.random() * a.length)];
  const YES = ["Correct. Who are you?", "Yes! Frame that one.", "Right. Even I didn't know that.", "Clean.", "Look at you, using your head.", "Yes. Do that in the exam.", "Correct. I'm almost impressed.", "That's the one. Next."];
  const NO = ["No. But said with confidence.", "Wrong. Better here than in the exam.", "Close. Not really, but close.", "Brave choice. Wrong, but brave.", "The notes covered this. The notes are hurt.", "Nope. Now you'll never forget it.", "That answer exists. Just not here."];
  const doneUrl = document.querySelector("[data-done]")?.dataset.done; // room challenges go to the scoreboard instead
  const offset = +(document.querySelector("[data-offset]")?.dataset.offset || 0);
  let i = 0, score = 0;
  document.querySelectorAll("[data-rich]").forEach((e) => window.rich(e, e.textContent, true));

  function show() {
    qs.forEach((q, n) => (q.hidden = n !== i));
    if (i < qs.length) return;
    if (doneUrl) return location.replace(doneUrl);
    end.hidden = false;
    end.querySelector("h1").textContent = `${score} out of ${qs.length}`;
    end.querySelector("p").textContent = score === qs.length ? "Perfect. I have nothing to say and I hate it."
      : score >= qs.length / 2 ? "Decent. The notes would like a word about the rest." : "We're going to pretend this didn't happen. Again.";
    if (score === qs.length) window.celebrate([{ type: "goal", title: "Perfect round!", text: "The lecturer is nervous." }]);
  }
  qs.forEach((q) => {
    const fb = q.querySelector(".fb");
    const choices = [...q.querySelectorAll(".choice")];
    choices.forEach((b) => (b.onclick = async () => {
      choices.forEach((c) => (c.disabled = true));
      const f = new FormData();
      f.set("pick", b.dataset.k);
      f.set("csrfmiddlewaretoken", window.csrf);
      let d;
      try {
        const r = await fetch(q.dataset.q, { method: "POST", body: f });
        if (r.status === 409) return location.replace(doneUrl); // time ran out
        if (!r.ok) throw 0;
        d = await r.json();
      } catch {
        window.toast("Couldn't check that. Try again.", "error");
        choices.forEach((c) => (c.disabled = false));
        return;
      }
      score += d.ok;
      if (!d.ok) b.classList.add("wrong");
      choices.find((c) => c.dataset.k === d.correct).classList.add("right");
      fb.querySelector("h2").textContent = any(d.ok ? YES : NO);
      window.rich(fb.querySelector("p"), d.why, true);
      fb.hidden = false;
      bar.style.width = (100 * (offset + i + 1)) / (offset + qs.length) + "%";
      fb.querySelector("button").focus();
      window.celebrate(d.events);
    }));
    const flag = fb.querySelector("[data-flag]");
    if (flag) flag.onclick = () => window.flagQuestion(flag);
    fb.querySelector("button").onclick = () => { i++; show(); };
  });
  if (qs.length) show();
})();
