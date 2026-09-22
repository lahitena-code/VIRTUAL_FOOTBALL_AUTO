/*
VIRTUAL_FOOTBALL_AUTO
V2 SECOND PROSPECTIVE RESULT COLLECTOR

- exact already-frozen V2 targets only
- full eventId is authoritative identity
- gameId used only for SportyBet lookup
- no fuzzy matching
- no prediction changes
- no DB writes
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091713585","gameId":"34960","home":"SAS","away":"ATA"},{"eventId":"sr:match:200026091713586","gameId":"35048","home":"BFC","away":"JUV"},{"eventId":"sr:match:200026091713587","gameId":"35141","home":"ROM","away":"CAG"},{"eventId":"sr:match:200026091713588","gameId":"35201","home":"NAP","away":"TOR"},{"eventId":"sr:match:200026091713589","gameId":"35276","home":"GEN","away":"FRO"},{"eventId":"sr:match:200026091713590","gameId":"35372","home":"UDI","away":"MON"},{"eventId":"sr:match:200026091713591","gameId":"35399","home":"PAR","away":"VEN"},{"eventId":"sr:match:200026091713592","gameId":"35426","home":"FIO","away":"COM"},{"eventId":"sr:match:200026091713593","gameId":"35671","home":"LAZ","away":"INT"},{"eventId":"sr:match:200026091713594","gameId":"35753","home":"LEC","away":"ACM"},{"eventId":"sr:match:200026091714245","gameId":"35845","home":"UNI","away":"TSG"},{"eventId":"sr:match:200026091714246","gameId":"35917","home":"SGE","away":"VFB"},{"eventId":"sr:match:200026091714247","gameId":"36002","home":"SCF","away":"BMG"},{"eventId":"sr:match:200026091714248","gameId":"36109","home":"SCH","away":"KOE"},{"eventId":"sr:match:200026091714249","gameId":"36218","home":"RBL","away":"MAI"},{"eventId":"sr:match:200026091714250","gameId":"36367","home":"SVE","away":"BMU"},{"eventId":"sr:match:200026091714251","gameId":"36405","home":"HSV","away":"PAD"},{"eventId":"sr:match:200026091714252","gameId":"36414","home":"SVW","away":"FCA"},{"eventId":"sr:match:200026091714253","gameId":"36423","home":"LEV","away":"BVB"},{"eventId":"sr:match:200026091715255","gameId":"36712","home":"LIL","away":"LYO"},{"eventId":"sr:match:200026091715256","gameId":"21144","home":"TRO","away":"AMO"},{"eventId":"sr:match:200026091715257","gameId":"24705","home":"B29","away":"PFC"},{"eventId":"sr:match:200026091715258","gameId":"24910","home":"AUX","away":"TOU"},{"eventId":"sr:match:200026091715259","gameId":"27943","home":"LEN","away":"LOR"},{"eventId":"sr:match:200026091715260","gameId":"37430","home":"ANG","away":"PSG"},{"eventId":"sr:match:200026091715261","gameId":"38102","home":"STR","away":"OLM"},{"eventId":"sr:match:200026091715262","gameId":"38279","home":"REN","away":"NCE"},{"eventId":"sr:match:200026091715263","gameId":"38304","home":"LEH","away":"MAN"},{"eventId":"sr:match:200026091711571","gameId":"38370","home":"LEE","away":"AST"},{"eventId":"sr:match:200026091711572","gameId":"38411","home":"ARS","away":"LIV"},{"eventId":"sr:match:200026091711573","gameId":"38438","home":"TOT","away":"BHA"},{"eventId":"sr:match:200026091711574","gameId":"38663","home":"CRY","away":"NEW"},{"eventId":"sr:match:200026091711575","gameId":"38748","home":"CHE","away":"HUL"},{"eventId":"sr:match:200026091711576","gameId":"38849","home":"EVE","away":"FUL"},{"eventId":"sr:match:200026091711577","gameId":"38987","home":"IPS","away":"COV"},{"eventId":"sr:match:200026091711578","gameId":"39008","home":"BRE","away":"NFO"},{"eventId":"sr:match:200026091711579","gameId":"39080","home":"BOU","away":"SUN"},{"eventId":"sr:match:200026091711580","gameId":"39137","home":"MCI","away":"MUN"},{"eventId":"sr:match:200026091714254","gameId":"36862","home":"RBL","away":"UNI"},{"eventId":"sr:match:200026091714255","gameId":"41167","home":"SVE","away":"VFB"},{"eventId":"sr:match:200026091714256","gameId":"41170","home":"SVW","away":"KOE"},{"eventId":"sr:match:200026091714257","gameId":"41181","home":"SCH","away":"BMU"},{"eventId":"sr:match:200026091714258","gameId":"41214","home":"HSV","away":"BMG"},{"eventId":"sr:match:200026091714259","gameId":"41239","home":"LEV","away":"TSG"},{"eventId":"sr:match:200026091714260","gameId":"41240","home":"FCA","away":"PAD"},{"eventId":"sr:match:200026091714261","gameId":"41272","home":"SGE","away":"MAI"},{"eventId":"sr:match:200026091714262","gameId":"41355","home":"SCF","away":"BVB"},{"eventId":"sr:match:200026091715264","gameId":"41358","home":"AMO","away":"OLM"},{"eventId":"sr:match:200026091714268","gameId":"43931","home":"FCA","away":"BMG"},{"eventId":"sr:match:200026091714269","gameId":"43951","home":"HSV","away":"BVB"}];

  const sleep = ms =>
    new Promise(resolve => setTimeout(resolve, ms));

  function xhrJSON(url) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const startedAt = new Date().toISOString();

      xhr.open("GET", url, true);

      xhr.onload = () => {
        const finishedAt = new Date().toISOString();

        let parsed = null;
        try {
          parsed = JSON.parse(xhr.responseText);
        } catch (e) {}

        resolve({
          url,
          status: xhr.status,
          startedAt,
          finishedAt,
          text: xhr.responseText,
          json: parsed
        });
      };

      xhr.onerror = () =>
        reject(new Error("XHR failed: " + url));

      xhr.send();
    });
  }

  function findExactEvent(obj, wantedEventId) {
    let found = null;

    function walk(x) {
      if (found || x == null) return;

      if (Array.isArray(x)) {
        for (const v of x) {
          walk(v);
          if (found) return;
        }
        return;
      }

      if (typeof x === "object") {
        if (
          x.eventId !== undefined &&
          String(x.eventId) === String(wantedEventId)
        ) {
          found = x;
          return;
        }

        for (const v of Object.values(x)) {
          walk(v);
          if (found) return;
        }
      }
    }

    walk(obj);
    return found;
  }

  function findTotalNum(obj) {
    let result = null;

    function walk(x) {
      if (result !== null || x == null) return;

      if (Array.isArray(x)) {
        for (const v of x) walk(v);
        return;
      }

      if (typeof x === "object") {
        if (
          x.totalNum !== undefined &&
          Number.isFinite(Number(x.totalNum))
        ) {
          result = Number(x.totalNum);
          return;
        }

        for (const v of Object.values(x)) {
          walk(v);
          if (result !== null) return;
        }
      }
    }

    walk(obj);
    return result;
  }

  const rawRequests = [];
  const recovered = [];
  const missing = [];
  const errors = [];

  for (let i = 0; i < TARGETS.length; i++) {
    const t = TARGETS[i];

    console.log(
      `[${i + 1}/${TARGETS.length}]`,
      t.gameId,
      t.home + "-" + t.away
    );

    let exact = null;

    try {
      let pageNum = 1;
      let maxPages = 1;

      while (
        pageNum <= maxPages &&
        pageNum <= 20
      ) {
        const url =
          "/api/ke/factsCenter/eventResultList" +
          "?pageNum=" + pageNum +
          "&pageSize=100" +
          "&gameId=" + encodeURIComponent(t.gameId) +
          "&_t=" + Date.now();

        const r = await xhrJSON(url);

        rawRequests.push({
          targetEventId: t.eventId,
          targetGameId: t.gameId,
          pageNum,
          url: r.url,
          status: r.status,
          startedAt: r.startedAt,
          finishedAt: r.finishedAt,
          responseText: r.text
        });

        if (r.status !== 200 || !r.json) {
          throw new Error(
            "HTTP/JSON failure status=" + r.status
          );
        }

        exact = findExactEvent(
          r.json,
          t.eventId
        );

        if (exact) break;

        if (pageNum === 1) {
          const totalNum = findTotalNum(r.json);

          if (totalNum !== null && totalNum >= 0) {
            maxPages = Math.max(
              1,
              Math.ceil(totalNum / 100)
            );
          }
        }

        pageNum++;
        await sleep(120);
      }

      if (exact) {
        recovered.push({
          target: t,
          exactEvent: exact
        });
      } else {
        missing.push(t);
      }

    } catch (err) {
      errors.push({
        target: t,
        error: String(err)
      });
    }

    await sleep(120);
  }

  const capturedAtUTC =
    new Date().toISOString();

  const output = {
    project: "VIRTUAL_FOOTBALL_AUTO",
    source: "SPORTYBET_EVENT_RESULT_LIST_BROWSER",
    batch: "V2_SECOND_PROSPECTIVE",
    capturedAtUTC,

    targetCount: TARGETS.length,
    recoveredCount: recovered.length,
    missingCount: missing.length,
    errorCount: errors.length,

    targets: TARGETS,
    recovered,
    missing,
    errors,
    rawRequests
  };

  window.__VFA_V2_BATCH2_RESULTS__ = output;

  console.log("=".repeat(78));
  console.log(
    "VFA INTELLIGENCE V2 — SECOND PROSPECTIVE RESULT COLLECTION"
  );
  console.log("Targets    :", TARGETS.length);
  console.log("Recovered  :", recovered.length);
  console.log("Missing    :", missing.length);
  console.log("Errors     :", errors.length);
  console.log("Capture UTC:", capturedAtUTC);
  console.log("=".repeat(78));

  const blob = new Blob(
    [JSON.stringify(output, null, 2)],
    { type: "application/json" }
  );

  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");

  const stamp = capturedAtUTC
    .replaceAll(":", "-")
    .replace(".", "-");

  anchor.href = objectUrl;
  anchor.download =
    "V2_second_prospective_results_exact50_" +
    stamp +
    ".json";

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
