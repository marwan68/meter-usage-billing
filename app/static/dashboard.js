const $ = id => document.getElementById(id);
const format = n => n.toLocaleString("en-US");
const dollars = n => "$" + Math.floor(n/1000000) + "." + String(n%1000000).padStart(6,"0");
const tenant = $("tenant");
tenant.value = sessionStorage.getItem("tenant") || "atlas";
let state, last, busy = false;

function notify(text, error=false) {
  $("notice").hidden = !text;
  $("notice").className = error ? "error" : "";
  $("notice").textContent = text;
}

async function api(path, payload, key) {
  const headers = {Authorization: "Bearer demo-" + tenant.value};
  if (key) headers["Idempotency-Key"] = key;
  if (payload) headers["Content-Type"] = "application/json";
  const res = await fetch(path, {headers, method: payload ? "POST" : "GET", body: JSON.stringify(payload)});
  const data = await res.json();
  if (!res.ok) {
    if (res.status === 401) throw Error("Demo data unavailable. Run the seed step in the README.");
    const detail = Array.isArray(data.detail) ? data.detail[0].msg : data.detail;
    throw Error(res.status + " · " + detail);
  }
  return data;
}

async function refresh() {
  const data = await api("/usage");
  state = data;
  $("period").textContent = new Date(data.start).toLocaleDateString("en-US", {
    timeZone:"UTC", month:"long", year:"numeric"
  }) + "  ·  Resets " + data.reset.slice(0,10) + " UTC";
  $("mode").textContent = data.mode === "fixture" ? "Local demo" : "Stripe test";
  const active = ["active", "trialing"].includes(data.status);
  $("plan").textContent = active ? data.plan : "Payment required";
  $("upgrade").hidden = data.mode !== "fixture" && (data.plan === "Pro" || !active);
  $("upgrade").textContent = !active ? "Resume Pro" : data.plan === "Free" ? "Upgrade to Pro" : "Cancel Pro";
  $("payment").hidden = data.mode !== "fixture" || data.plan !== "Pro";
  for (const metric of ["calls", "tokens"]) {
    const count = data.used[metric], limit = data.limits[metric];
    $(metric).textContent = format(count);
    $(metric + "Bar").max = limit;
    $(metric + "Bar").value = count;
    $(metric + "Label").textContent = format(limit) + " limit · " + format(Math.max(0,limit-count)) + " left";
  }
  $("cost").textContent = dollars(data.used.cost_microusd);
  $("alerts").textContent = data.alerts.join(" ");
  $("events").replaceChildren();
  $("empty").hidden = data.recent.length > 0;
  for (const event of data.recent) {
    const row = $("events").insertRow();
    row.title = "Event #" + event.event_id + " · " + event.occurred_at.slice(0,10);
    for (const text of [event.occurred_at.slice(11,19),format(event.tokens),dollars(event.cost_microusd)]) {
      row.insertCell().textContent = text;
    }
  }
}

async function run(task) {
  if (busy) return;
  busy = true;
  tenant.disabled = true;
  notify("");
  const selected = tenant.value;
  try {
    await task();
  } catch (err) {
    notify(err.message, true);
  } finally {
    busy = false;
    tenant.disabled = false;
    $("replay").disabled = !last;
    if (selected !== tenant.value) run(refresh);
  }
}

function send(request) {
  return run(async () => {
    const retry = request === last;
    last = request;
    const result = await api("/generate", request.counts, request.key);
    await refresh();
    notify((retry ? "Retried" : "Recorded") + " request · Event #" + result.event_id +
           " · " + format(result.tokens) + " tokens · " + dollars(result.cost_microusd));
  });
}
$("generate").onsubmit = e => {
  e.preventDefault();
  const counts = Object.fromEntries([...document.querySelectorAll("input")].map(el => [el.id, el.valueAsNumber]));
  send({counts, key:crypto.randomUUID()});
};
$("replay").onclick = () => send(last);
$("refresh").onclick = () => run(refresh);
tenant.onchange = () => {
  sessionStorage.setItem("tenant", tenant.value);
  last = state = undefined;
  run(refresh);
};
const fixture = (action, session_id) => api("/fixtures/subscription", {action, session_id});
$("payment").onclick = () => run(async () => {
  await fixture("unpaid");
  await refresh();
  notify("Payment missed. Resume Pro to restore access.");
});
$("upgrade").onclick = () => {
  if (!state) return;
  $("title").textContent = $("upgrade").textContent;
  $("description").textContent = state.plan === "Pro" ? "Return to Free limits. This month's usage stays on your account." :
    "Pro includes 10,000 API calls and 1,000,000 tokens per month. " +
    (state.mode === "fixture" ? "This is a simulated subscription." : "Continue to Stripe test Checkout.");
  $("confirm").showModal();
};
$("back").onclick = () => $("confirm").close();
$("proceed").onclick = () => {
  $("confirm").close();
  run(async () => {
    if (state.plan === "Pro") await fixture("cancel");
    else if (state.status === "past_due") await fixture("resume");
    else {
      const session = await api("/checkout", {});
      if (session.mode === "stripe_test") return location.assign(session.url);
      await fixture("complete",session.id);
    }
    await refresh();
    notify("Subscription updated · " + state.plan);
  });
};
run(async () => {
  await refresh();
  if (location.search.includes("checkout=complete") && state.plan !== "Pro")
    notify("Waiting for Stripe confirmation. Refresh usage shortly.");
});
