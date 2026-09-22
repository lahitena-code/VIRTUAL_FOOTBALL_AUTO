/*
VIRTUAL_FOOTBALL_AUTO
Batch 5 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId": "sr:match:200026091211549", "gameId": "17550", "home": "CHE", "away": "LIV"}, {"eventId": "sr:match:200026091211550", "gameId": "25506", "home": "BOU", "away": "LEE"}, {"eventId": "sr:match:200026091211551", "gameId": "27077", "home": "CRY", "away": "SUN"}, {"eventId": "sr:match:200026091211552", "gameId": "30400", "home": "COV", "away": "AST"}, {"eventId": "sr:match:200026091211553", "gameId": "30924", "home": "MUN", "away": "MCI"}, {"eventId": "sr:match:200026091211554", "gameId": "31129", "home": "BHA", "away": "HUL"}, {"eventId": "sr:match:200026091211555", "gameId": "31413", "home": "EVE", "away": "ARS"}, {"eventId": "sr:match:200026091211556", "gameId": "31508", "home": "NEW", "away": "IPS"}, {"eventId": "sr:match:200026091211557", "gameId": "32443", "home": "NFO", "away": "TOT"}, {"eventId": "sr:match:200026091211558", "gameId": "32775", "home": "FUL", "away": "BRE"}, {"eventId": "sr:match:200026091214629", "gameId": "43093", "home": "VFB", "away": "SVE"}, {"eventId": "sr:match:200026091214630", "gameId": "43487", "home": "BMU", "away": "MAI"}, {"eventId": "sr:match:200026091214631", "gameId": "43515", "home": "BVB", "away": "LEV"}, {"eventId": "sr:match:200026091214632", "gameId": "44030", "home": "SCF", "away": "FCA"}, {"eventId": "sr:match:200026091214633", "gameId": "46776", "home": "SVW", "away": "PAD"}, {"eventId": "sr:match:200026091214634", "gameId": "47994", "home": "SGE", "away": "HSV"}, {"eventId": "sr:match:200026091214635", "gameId": "48420", "home": "TSG", "away": "BMG"}, {"eventId": "sr:match:200026091214636", "gameId": "48438", "home": "SCH", "away": "UNI"}, {"eventId": "sr:match:200026091214637", "gameId": "48439", "home": "RBL", "away": "KOE"}, {"eventId": "sr:match:200026091212549", "gameId": "25340", "home": "RAC", "away": "MCF"}, {"eventId": "sr:match:200026091212550", "gameId": "45595", "home": "CEL", "away": "ATM"}, {"eventId": "sr:match:200026091212551", "gameId": "48562", "home": "VCF", "away": "RMA"}, {"eventId": "sr:match:200026091212552", "gameId": "48563", "home": "ESP", "away": "FCB"}, {"eventId": "sr:match:200026091212553", "gameId": "48688", "home": "LEV", "away": "RAY"}, {"eventId": "sr:match:200026091212554", "gameId": "48711", "home": "RSO", "away": "ALA"}, {"eventId": "sr:match:200026091212555", "gameId": "49897", "home": "VIL", "away": "RBB"}, {"eventId": "sr:match:200026091212556", "gameId": "50450", "home": "SEV", "away": "RCD"}, {"eventId": "sr:match:200026091212557", "gameId": "50515", "home": "BIL", "away": "GET"}, {"eventId": "sr:match:200026091212558", "gameId": "50516", "home": "OSA", "away": "ELC"}, {"eventId": "sr:match:200026091215630", "gameId": "43523", "home": "OLM", "away": "AUX"}, {"eventId": "sr:match:200026091215631", "gameId": "44210", "home": "LIL", "away": "PFC"}, {"eventId": "sr:match:200026091215632", "gameId": "45472", "home": "LYO", "away": "TOU"}, {"eventId": "sr:match:200026091215633", "gameId": "47147", "home": "LEH", "away": "REN"}, {"eventId": "sr:match:200026091215634", "gameId": "49188", "home": "STR", "away": "ANG"}, {"eventId": "sr:match:200026091215635", "gameId": "49398", "home": "LOR", "away": "PSG"}, {"eventId": "sr:match:200026091215636", "gameId": "49902", "home": "MAN", "away": "LEN"}, {"eventId": "sr:match:200026091215637", "gameId": "50419", "home": "TRO", "away": "AMO"}, {"eventId": "sr:match:200026091215638", "gameId": "51394", "home": "NCE", "away": "B29"}, {"eventId": "sr:match:200026091213559", "gameId": "51407", "home": "VEN", "away": "TOR"}, {"eventId": "sr:match:200026091213560", "gameId": "51408", "home": "INT", "away": "LAZ"}, {"eventId": "sr:match:200026091213561", "gameId": "51409", "home": "UDI", "away": "ROM"}, {"eventId": "sr:match:200026091213562", "gameId": "51410", "home": "COM", "away": "FIO"}, {"eventId": "sr:match:200026091213563", "gameId": "51411", "home": "GEN", "away": "ACM"}, {"eventId": "sr:match:200026091213564", "gameId": "51412", "home": "MON", "away": "JUV"}, {"eventId": "sr:match:200026091213565", "gameId": "51492", "home": "LEC", "away": "NAP"}, {"eventId": "sr:match:200026091213566", "gameId": "51493", "home": "FRO", "away": "ATA"}, {"eventId": "sr:match:200026091213567", "gameId": "51524", "home": "SAS", "away": "CAG"}, {"eventId": "sr:match:200026091213568", "gameId": "51525", "home": "BFC", "away": "PAR"}, {"eventId": "sr:match:200026091214638", "gameId": "17805", "home": "TSG", "away": "PAD"}, {"eventId": "sr:match:200026091214639", "gameId": "26127", "home": "VFB", "away": "KOE"}, {"eventId": "sr:match:200026091214640", "gameId": "32834", "home": "SVW", "away": "LEV"}, {"eventId": "sr:match:200026091214641", "gameId": "42670", "home": "SCF", "away": "MAI"}, {"eventId": "sr:match:200026091214642", "gameId": "47736", "home": "RBL", "away": "BVB"}, {"eventId": "sr:match:200026091214643", "gameId": "48000", "home": "SGE", "away": "BMG"}, {"eventId": "sr:match:200026091214644", "gameId": "48046", "home": "UNI", "away": "HSV"}, {"eventId": "sr:match:200026091214645", "gameId": "48477", "home": "BMU", "away": "SVE"}, {"eventId": "sr:match:200026091214646", "gameId": "48481", "home": "SCH", "away": "FCA"}, {"eventId": "sr:match:200026091215642", "gameId": "48689", "home": "LEH", "away": "ANG"}, {"eventId": "sr:match:200026091214652", "gameId": "46088", "home": "FCA", "away": "MAI"}, {"eventId": "sr:match:200026091214655", "gameId": "46908", "home": "BMU", "away": "KOE"}];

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
    batch: "BATCH5",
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

  window.__VFA_BATCH5_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH5 RESULT COLLECTION");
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
    `Batch5_results_exact60_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
