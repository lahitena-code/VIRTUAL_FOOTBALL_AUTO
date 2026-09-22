/*
VIRTUAL_FOOTBALL_AUTO
VFA Intelligence V2 — first prospective exact result collector.

IMPORTANT:
- targets come ONLY from already-frozen V2 predictions
- short gameId is used ONLY to query SportyBet
- full eventId is the authoritative settlement identity
- no fuzzy matching
- no prediction/rule changes
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091611291","gameId":"28836","home":"NFO","away":"COV"},{"eventId":"sr:match:200026091611292","gameId":"30402","home":"NEW","away":"BHA"},{"eventId":"sr:match:200026091611293","gameId":"30790","home":"CHE","away":"SUN"},{"eventId":"sr:match:200026091611294","gameId":"39001","home":"FUL","away":"LEE"},{"eventId":"sr:match:200026091611295","gameId":"39101","home":"ARS","away":"BRE"},{"eventId":"sr:match:200026091611296","gameId":"39942","home":"TOT","away":"HUL"},{"eventId":"sr:match:200026091611297","gameId":"40472","home":"MUN","away":"LIV"},{"eventId":"sr:match:200026091611298","gameId":"40557","home":"CRY","away":"MCI"},{"eventId":"sr:match:200026091611299","gameId":"41031","home":"AST","away":"BOU"},{"eventId":"sr:match:200026091611300","gameId":"41558","home":"EVE","away":"IPS"},{"eventId":"sr:match:200026091612299","gameId":"32800","home":"ATM","away":"RMA"},{"eventId":"sr:match:200026091612300","gameId":"34231","home":"FCB","away":"VIL"},{"eventId":"sr:match:200026091612301","gameId":"39314","home":"ALA","away":"RCD"},{"eventId":"sr:match:200026091612302","gameId":"41000","home":"RAY","away":"ELC"},{"eventId":"sr:match:200026091612303","gameId":"41391","home":"OSA","away":"MCF"},{"eventId":"sr:match:200026091612304","gameId":"41902","home":"SEV","away":"RSO"},{"eventId":"sr:match:200026091612305","gameId":"41943","home":"RBB","away":"VCF"},{"eventId":"sr:match:200026091612306","gameId":"41948","home":"BIL","away":"ESP"},{"eventId":"sr:match:200026091612307","gameId":"41971","home":"RAC","away":"CEL"},{"eventId":"sr:match:200026091612308","gameId":"42000","home":"GET","away":"LEV"},{"eventId":"sr:match:200026091613315","gameId":"48262","home":"UDI","away":"NAP"},{"eventId":"sr:match:200026091613316","gameId":"48332","home":"LAZ","away":"BFC"},{"eventId":"sr:match:200026091613317","gameId":"48407","home":"CAG","away":"FRO"},{"eventId":"sr:match:200026091613318","gameId":"48408","home":"SAS","away":"COM"},{"eventId":"sr:match:200026091613319","gameId":"48597","home":"VEN","away":"ROM"},{"eventId":"sr:match:200026091613320","gameId":"48634","home":"TOR","away":"FIO"},{"eventId":"sr:match:200026091613321","gameId":"48637","home":"INT","away":"ACM"},{"eventId":"sr:match:200026091613322","gameId":"48782","home":"JUV","away":"PAR"},{"eventId":"sr:match:200026091613323","gameId":"48877","home":"LEC","away":"GEN"},{"eventId":"sr:match:200026091613324","gameId":"49296","home":"MON","away":"ATA"},{"eventId":"sr:match:200026091614029","gameId":"16847","home":"LEV","away":"SVW"},{"eventId":"sr:match:200026091614030","gameId":"18127","home":"TSG","away":"SVE"},{"eventId":"sr:match:200026091614031","gameId":"20311","home":"KOE","away":"RBL"},{"eventId":"sr:match:200026091614032","gameId":"20383","home":"FCA","away":"BMU"},{"eventId":"sr:match:200026091614033","gameId":"20976","home":"SCH","away":"SGE"},{"eventId":"sr:match:200026091614034","gameId":"22911","home":"PAD","away":"VFB"},{"eventId":"sr:match:200026091614035","gameId":"29157","home":"BVB","away":"SCF"},{"eventId":"sr:match:200026091614036","gameId":"29436","home":"UNI","away":"BMG"},{"eventId":"sr:match:200026091614037","gameId":"30490","home":"MAI","away":"HSV"},{"eventId":"sr:match:200026091615042","gameId":"37935","home":"AMO","away":"LIL"},{"eventId":"sr:match:200026091614038","gameId":"34527","home":"TSG","away":"SCF"},{"eventId":"sr:match:200026091614039","gameId":"44980","home":"KOE","away":"SVE"},{"eventId":"sr:match:200026091614040","gameId":"45031","home":"SCH","away":"SVW"},{"eventId":"sr:match:200026091614041","gameId":"45095","home":"FCA","away":"RBL"},{"eventId":"sr:match:200026091614042","gameId":"46023","home":"UNI","away":"VFB"},{"eventId":"sr:match:200026091614043","gameId":"46042","home":"LEV","away":"BVB"},{"eventId":"sr:match:200026091614044","gameId":"46043","home":"BMG","away":"HSV"},{"eventId":"sr:match:200026091614045","gameId":"46045","home":"MAI","away":"BMU"},{"eventId":"sr:match:200026091614046","gameId":"46242","home":"PAD","away":"SGE"}];

  const sleep = ms =>
    new Promise(resolve => setTimeout(resolve, ms));

  function xhrJSON(url) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const startedAt =
        new Date().toISOString();

      xhr.open("GET", url, true);

      xhr.onload = () => {
        const finishedAt =
          new Date().toISOString();

        let parsed = null;

        try {
          parsed =
            JSON.parse(xhr.responseText);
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
        reject(
          new Error("XHR failed: " + url)
        );

      xhr.send();
    });
  }

  function findExactEvent(
    obj,
    wantedEventId
  ) {
    let found = null;

    function walk(x) {
      if (found || x == null)
        return;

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
          String(x.eventId) ===
          String(wantedEventId)
        ) {
          found = x;
          return;
        }

        for (
          const v of Object.values(x)
        ) {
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
      if (
        result !== null ||
        x == null
      ) return;

      if (Array.isArray(x)) {
        for (const v of x)
          walk(v);
        return;
      }

      if (typeof x === "object") {

        if (
          x.totalNum !== undefined &&
          Number.isFinite(
            Number(x.totalNum)
          )
        ) {
          result =
            Number(x.totalNum);
          return;
        }

        for (
          const v of Object.values(x)
        ) {
          walk(v);

          if (result !== null)
            return;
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

  for (
    let i = 0;
    i < TARGETS.length;
    i++
  ) {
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
          "&gameId=" +
          encodeURIComponent(t.gameId) +
          "&_t=" + Date.now();

        const r =
          await xhrJSON(url);

        rawRequests.push({
          targetEventId:
            t.eventId,
          targetGameId:
            t.gameId,
          pageNum,
          url: r.url,
          status: r.status,
          startedAt:
            r.startedAt,
          finishedAt:
            r.finishedAt,
          responseText:
            r.text
        });

        if (
          r.status !== 200 ||
          !r.json
        ) {
          throw new Error(
            "HTTP/JSON failure status=" +
            r.status
          );
        }

        exact =
          findExactEvent(
            r.json,
            t.eventId
          );

        if (exact)
          break;

        if (pageNum === 1) {
          const totalNum =
            findTotalNum(r.json);

          if (
            totalNum !== null &&
            totalNum >= 0
          ) {
            maxPages =
              Math.max(
                1,
                Math.ceil(
                  totalNum / 100
                )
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
    project:
      "VIRTUAL_FOOTBALL_AUTO",

    source:
      "SPORTYBET_EVENT_RESULT_LIST_BROWSER",

    batch:
      "V2_FIRST_PROSPECTIVE",

    capturedAtUTC,

    targetCount:
      TARGETS.length,

    recoveredCount:
      recovered.length,

    missingCount:
      missing.length,

    errorCount:
      errors.length,

    targets:
      TARGETS,

    recovered,
    missing,
    errors,
    rawRequests
  };

  window.__VFA_V2_RESULTS__ =
    output;

  console.log(
    "=".repeat(78)
  );

  console.log(
    "VFA INTELLIGENCE V2 — " +
    "FIRST PROSPECTIVE RESULT COLLECTION"
  );

  console.log(
    "Targets    :",
    TARGETS.length
  );

  console.log(
    "Recovered  :",
    recovered.length
  );

  console.log(
    "Missing    :",
    missing.length
  );

  console.log(
    "Errors     :",
    errors.length
  );

  console.log(
    "Capture UTC:",
    capturedAtUTC
  );

  console.log(
    "=".repeat(78)
  );

  const blob =
    new Blob(
      [
        JSON.stringify(
          output,
          null,
          2
        )
      ],
      {
        type:
          "application/json"
      }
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
    "V2_first_prospective_results_exact49_" +
    stamp +
    ".json";

  document.body.appendChild(
    anchor
  );

  anchor.click();
  anchor.remove();

  setTimeout(
    () =>
      URL.revokeObjectURL(
        objectUrl
      ),
    5000
  );
})();
