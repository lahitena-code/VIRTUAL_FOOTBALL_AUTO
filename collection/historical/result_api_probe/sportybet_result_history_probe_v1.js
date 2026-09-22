(() => {
  "use strict";

  const VERSION = "SPORTYBET_RESULT_HISTORY_PROBE_V1";
  const CONTROL_GAME_ID = "31483";

  async function query(label, url) {
    console.log("QUERY:", label);

    try {
      const response = await fetch(url, {
        method: "GET",
        credentials: "include",
        cache: "no-store",
        headers: {
          "Accept": "application/json, text/plain, */*"
        }
      });

      const text = await response.text();

      let data = null;

      try {
        data = JSON.parse(text);
      } catch (_) {}

      const eventIds = [];

      function walk(x) {
        if (eventIds.length >= 20) return;

        if (Array.isArray(x)) {
          for (const v of x) {
            walk(v);
            if (eventIds.length >= 20) break;
          }
          return;
        }

        if (x && typeof x === "object") {
          if (x.eventId != null) {
            eventIds.push(String(x.eventId));
          }

          for (const v of Object.values(x)) {
            walk(v);
            if (eventIds.length >= 20) break;
          }
        }
      }

      if (data) {
        walk(data);
      }

      const summary = {
        label,
        url,
        httpStatus: response.status,
        ok: response.ok,
        textLength: text.length,
        topLevelKeys:
          data &&
          typeof data === "object" &&
          !Array.isArray(data)
            ? Object.keys(data)
            : [],
        sampleEventIds: [...new Set(eventIds)]
      };

      console.log(JSON.stringify(summary, null, 2));

      return summary;

    } catch (err) {
      const summary = {
        label,
        url,
        ok: false,
        error: String(err)
      };

      console.log(JSON.stringify(summary, null, 2));

      return summary;
    }
  }

  async function main() {
    console.log(
      "===================================================================================================="
    );
    console.log(
      "VIRTUAL_FOOTBALL_AUTO — HISTORICAL RESULT API PROBE V1"
    );
    console.log(
      "===================================================================================================="
    );

    console.log("Version          :", VERSION);
    console.log("Mode             : READ ONLY");
    console.log("Database access  : NONE");
    console.log("Historical import: NO");
    console.log("Requests planned : 3");
    console.log("");

    const output = [];

    output.push(
      await query(
        "NO_GAMEID_PAGE1",
        "factsCenter/eventResultList?pageNum=1&pageSize=100"
      )
    );

    output.push(
      await query(
        "NO_GAMEID_PAGE2",
        "factsCenter/eventResultList?pageNum=2&pageSize=100"
      )
    );

    output.push(
      await query(
        "CONTROL_GAMEID_PAGE1",
        "factsCenter/eventResultList" +
        "?pageNum=1&pageSize=100" +
        "&gameId=" + encodeURIComponent(CONTROL_GAME_ID)
      )
    );

    window.__VFA_HISTORICAL_RESULT_PROBE_V1__ = {
      version: VERSION,
      capturedAtUtc: new Date().toISOString(),
      results: output
    };

    console.log("");
    console.log("SQLite writes     : 0");
    console.log("Phase-2 changed   : NO");
    console.log(
      "STATUS            : HISTORICAL_RESULT_API_PROBE_COMPLETE"
    );
    console.log(
      "===================================================================================================="
    );
  }

  main();
})();
