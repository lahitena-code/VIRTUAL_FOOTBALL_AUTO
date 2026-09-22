/*
VIRTUAL_FOOTBALL_AUTO
Batch 6 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091211639","gameId":"31978","home":"HUL","away":"BOU"},{"eventId":"sr:match:200026091211640","gameId":"32132","home":"MCI","away":"COV"},{"eventId":"sr:match:200026091211641","gameId":"32840","home":"AST","away":"EVE"},{"eventId":"sr:match:200026091211642","gameId":"40265","home":"ARS","away":"NFO"},{"eventId":"sr:match:200026091211643","gameId":"41204","home":"TOT","away":"BHA"},{"eventId":"sr:match:200026091211644","gameId":"44021","home":"LEE","away":"CHE"},{"eventId":"sr:match:200026091211645","gameId":"44063","home":"LIV","away":"FUL"},{"eventId":"sr:match:200026091211646","gameId":"47951","home":"NEW","away":"BRE"},{"eventId":"sr:match:200026091211647","gameId":"47992","home":"IPS","away":"CRY"},{"eventId":"sr:match:200026091211648","gameId":"47994","home":"SUN","away":"MUN"},{"eventId":"sr:match:200026091214701","gameId":"45772","home":"HSV","away":"BMU"},{"eventId":"sr:match:200026091214702","gameId":"45774","home":"UNI","away":"SCF"},{"eventId":"sr:match:200026091214703","gameId":"45781","home":"SVE","away":"SVW"},{"eventId":"sr:match:200026091214704","gameId":"45782","home":"KOE","away":"BVB"},{"eventId":"sr:match:200026091214705","gameId":"46966","home":"SCH","away":"LEV"},{"eventId":"sr:match:200026091214706","gameId":"47016","home":"BMG","away":"VFB"},{"eventId":"sr:match:200026091214707","gameId":"47032","home":"MAI","away":"TSG"},{"eventId":"sr:match:200026091214708","gameId":"47054","home":"FCA","away":"SGE"},{"eventId":"sr:match:200026091214709","gameId":"47147","home":"PAD","away":"RBL"},{"eventId":"sr:match:200026091212639","gameId":"48000","home":"ALA","away":"BIL"},{"eventId":"sr:match:200026091212640","gameId":"48016","home":"RCD","away":"VCF"},{"eventId":"sr:match:200026091212641","gameId":"48046","home":"RAY","away":"CEL"},{"eventId":"sr:match:200026091212642","gameId":"48047","home":"RAC","away":"GET"},{"eventId":"sr:match:200026091212643","gameId":"48054","home":"RBB","away":"ESP"},{"eventId":"sr:match:200026091212644","gameId":"48070","home":"RMA","away":"OSA"},{"eventId":"sr:match:200026091212645","gameId":"48078","home":"ELC","away":"LEV"},{"eventId":"sr:match:200026091212646","gameId":"48081","home":"FCB","away":"RSO"},{"eventId":"sr:match:200026091212647","gameId":"48082","home":"MCF","away":"SEV"},{"eventId":"sr:match:200026091212648","gameId":"48084","home":"ATM","away":"VIL"},{"eventId":"sr:match:200026091215702","gameId":"47219","home":"AMO","away":"LYO"},{"eventId":"sr:match:200026091215703","gameId":"47530","home":"LEN","away":"OLM"},{"eventId":"sr:match:200026091215704","gameId":"47581","home":"PSG","away":"STR"},{"eventId":"sr:match:200026091215705","gameId":"47629","home":"B29","away":"MAN"},{"eventId":"sr:match:200026091215706","gameId":"47736","home":"REN","away":"LOR"},{"eventId":"sr:match:200026091215707","gameId":"48171","home":"PFC","away":"NCE"},{"eventId":"sr:match:200026091215708","gameId":"48203","home":"LIL","away":"TOU"},{"eventId":"sr:match:200026091215709","gameId":"48207","home":"AUX","away":"LEH"},{"eventId":"sr:match:200026091215710","gameId":"48283","home":"ANG","away":"TRO"},{"eventId":"sr:match:200026091214710","gameId":"47864","home":"SVE","away":"TSG"},{"eventId":"sr:match:200026091214711","gameId":"47889","home":"LEV","away":"RBL"},{"eventId":"sr:match:200026091214712","gameId":"47900","home":"SCH","away":"BVB"},{"eventId":"sr:match:200026091214713","gameId":"47902","home":"KOE","away":"SVW"},{"eventId":"sr:match:200026091214714","gameId":"47946","home":"FCA","away":"UNI"},{"eventId":"sr:match:200026091214715","gameId":"48440","home":"HSV","away":"SCF"},{"eventId":"sr:match:200026091214716","gameId":"48444","home":"BMG","away":"BMU"},{"eventId":"sr:match:200026091214717","gameId":"48446","home":"PAD","away":"VFB"},{"eventId":"sr:match:200026091214718","gameId":"48456","home":"MAI","away":"SGE"},{"eventId":"sr:match:200026091215711","gameId":"48464","home":"AMO","away":"STR"},{"eventId":"sr:match:200026091214719","gameId":"48560","home":"BMG","away":"SCF"},{"eventId":"sr:match:200026091214720","gameId":"48562","home":"BVB","away":"SVW"}];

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

      while (pageNum <= maxPages && pageNum <= 20) {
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
            `HTTP/JSON failure status=${r.status}`
          );
        }

        exact = findExactEvent(
          r.json,
          t.eventId
        );

        if (exact) break;

        if (pageNum === 1) {
          const totalNum = findTotalNum(r.json);

          if (
            totalNum !== null &&
            totalNum >= 0
          ) {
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
    batch: "BATCH6",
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

  window.__VFA_BATCH6_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH6 RESULT COLLECTION");
  console.log("Targets    :", TARGETS.length);
  console.log("Recovered  :", recovered.length);
  console.log("Missing    :", missing.length);
  console.log("Errors     :", errors.length);
  console.log("Capture UTC:", capturedAtUTC);
  console.log("=".repeat(70));

  const blob = new Blob(
    [JSON.stringify(output, null, 2)],
    { type: "application/json" }
  );

  const objectUrl =
    URL.createObjectURL(blob);

  const anchor =
    document.createElement("a");

  const stamp =
    capturedAtUTC
      .replaceAll(":", "-")
      .replace(".", "-");

  anchor.href = objectUrl;
  anchor.download =
    `Batch6_results_exact50_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
