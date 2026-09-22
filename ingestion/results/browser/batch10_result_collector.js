/*
VIRTUAL_FOOTBALL_AUTO
Batch 8 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091413515","gameId":"21165","home":"NAP","away":"PAR"},{"eventId":"sr:match:200026091413516","gameId":"26964","home":"COM","away":"TOR"},{"eventId":"sr:match:200026091413517","gameId":"27012","home":"CAG","away":"UDI"},{"eventId":"sr:match:200026091413518","gameId":"27019","home":"SAS","away":"GEN"},{"eventId":"sr:match:200026091413519","gameId":"27128","home":"MON","away":"JUV"},{"eventId":"sr:match:200026091413520","gameId":"27149","home":"LAZ","away":"ACM"},{"eventId":"sr:match:200026091413521","gameId":"27162","home":"FIO","away":"BFC"},{"eventId":"sr:match:200026091413522","gameId":"27180","home":"ROM","away":"ATA"},{"eventId":"sr:match:200026091413523","gameId":"27241","home":"LEC","away":"FRO"},{"eventId":"sr:match:200026091413524","gameId":"27256","home":"INT","away":"VEN"},{"eventId":"sr:match:200026091414394","gameId":"27396","home":"MAI","away":"SGE"},{"eventId":"sr:match:200026091414396","gameId":"27442","home":"RBL","away":"KOE"},{"eventId":"sr:match:200026091414397","gameId":"27608","home":"SCH","away":"SCF"},{"eventId":"sr:match:200026091414398","gameId":"27615","home":"BMU","away":"SVW"},{"eventId":"sr:match:200026091414399","gameId":"27629","home":"BMG","away":"UNI"},{"eventId":"sr:match:200026091414400","gameId":"27636","home":"PAD","away":"SVE"},{"eventId":"sr:match:200026091414401","gameId":"27857","home":"LEV","away":"BVB"},{"eventId":"sr:match:200026091414403","gameId":"30104","home":"BMG","away":"UNI"},{"eventId":"sr:match:200026091414404","gameId":"30132","home":"PAD","away":"SVE"},{"eventId":"sr:match:200026091414405","gameId":"31292","home":"LEV","away":"BVB"},{"eventId":"sr:match:200026091415402","gameId":"28481","home":"LOR","away":"OLM"},{"eventId":"sr:match:200026091415403","gameId":"28562","home":"LOR","away":"OLM"},{"eventId":"sr:match:200026091415406","gameId":"28864","home":"B29","away":"AMO"},{"eventId":"sr:match:200026091415407","gameId":"28907","home":"B29","away":"AMO"},{"eventId":"sr:match:200026091415410","gameId":"28991","home":"LIL","away":"ANG"},{"eventId":"sr:match:200026091415411","gameId":"29035","home":"LIL","away":"ANG"},{"eventId":"sr:match:200026091415412","gameId":"29074","home":"LEH","away":"PFC"},{"eventId":"sr:match:200026091415413","gameId":"29076","home":"LEH","away":"PFC"},{"eventId":"sr:match:200026091415416","gameId":"29168","home":"LEN","away":"MAN"},{"eventId":"sr:match:200026091415417","gameId":"29452","home":"LEN","away":"MAN"},{"eventId":"sr:match:200026091411530","gameId":"23155","home":"CRY","away":"FUL"},{"eventId":"sr:match:200026091411531","gameId":"29544","home":"LEE","away":"SUN"},{"eventId":"sr:match:200026091411532","gameId":"29548","home":"AST","away":"NEW"},{"eventId":"sr:match:200026091411533","gameId":"29563","home":"IPS","away":"BOU"},{"eventId":"sr:match:200026091411534","gameId":"29597","home":"MUN","away":"EVE"},{"eventId":"sr:match:200026091411535","gameId":"29703","home":"ARS","away":"BHA"},{"eventId":"sr:match:200026091411536","gameId":"29855","home":"TOT","away":"CHE"},{"eventId":"sr:match:200026091411537","gameId":"29893","home":"MCI","away":"HUL"},{"eventId":"sr:match:200026091411538","gameId":"29902","home":"BRE","away":"NFO"},{"eventId":"sr:match:200026091411539","gameId":"29919","home":"LIV","away":"COV"},{"eventId":"sr:match:200026091413525","gameId":"30583","home":"FIO","away":"VEN"},{"eventId":"sr:match:200026091413526","gameId":"30586","home":"FIO","away":"VEN"},{"eventId":"sr:match:200026091413527","gameId":"30648","home":"LAZ","away":"GEN"},{"eventId":"sr:match:200026091413528","gameId":"30656","home":"LAZ","away":"GEN"},{"eventId":"sr:match:200026091413535","gameId":"30735","home":"INT","away":"JUV"},{"eventId":"sr:match:200026091413536","gameId":"30737","home":"INT","away":"JUV"},{"eventId":"sr:match:200026091413537","gameId":"30891","home":"CAG","away":"PAR"},{"eventId":"sr:match:200026091413538","gameId":"30923","home":"CAG","away":"PAR"},{"eventId":"sr:match:200026091413541","gameId":"31197","home":"ATA","away":"UDI"},{"eventId":"sr:match:200026091413542","gameId":"31211","home":"ATA","away":"UDI"},{"eventId":"sr:match:200026091415419","gameId":"32436","home":"LOR","away":"TOU"},{"eventId":"sr:match:200026091415420","gameId":"33124","home":"LOR","away":"TOU"},{"eventId":"sr:match:200026091415421","gameId":"33147","home":"PSG","away":"OLM"},{"eventId":"sr:match:200026091415424","gameId":"33988","home":"LEH","away":"ANG"},{"eventId":"sr:match:200026091415425","gameId":"34213","home":"PFC","away":"AUX"},{"eventId":"sr:match:200026091415426","gameId":"34382","home":"PFC","away":"AUX"},{"eventId":"sr:match:200026091415427","gameId":"35505","home":"LEN","away":"TRO"},{"eventId":"sr:match:200026091415428","gameId":"35649","home":"LEN","away":"TRO"},{"eventId":"sr:match:200026091415433","gameId":"38243","home":"LIL","away":"NCE"},{"eventId":"sr:match:200026091415434","gameId":"38524","home":"LIL","away":"NCE"}];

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
    batch: "BATCH10",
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

  window.__VFA_BATCH10_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH10 RESULT COLLECTION");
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
    `Batch10_results_exact60_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
