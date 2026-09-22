(() => {
  "use strict";

  const VERSION =
    "SPORTYBET_DATE_RANGE_JAN01_V2_VALIDATION";

  // ==========================================================
  // FULL HISTORICAL COLLECTION
  // Validated date-based historical range:
  // 2026-01-01 -> 2026-09-15
  // ==========================================================

  const START_DATE =
    "2026-01-01";

  const END_DATE =
    "2026-01-01";

  const SPORT_ID =
    "sr:sport:202120001";

  const PAGE_SIZE =
    100;

  const MAX_PAGES_PER_DAY =
    50;

  const REQUEST_DELAY_MS =
    500;

  const DAY_DELAY_MS =
    1000;

  const EAT_OFFSET =
    "+03:00";

  const PROGRESS_KEY =
    "VFA_DATE_RANGE_JAN01_V2_VALIDATION_" +
    START_DATE +
    "_" +
    END_DATE;


  const sleep = ms =>
    new Promise(resolve =>
      setTimeout(resolve, ms)
    );


  function dateRange(
    startDate,
    endDate
  ) {
    const out = [];

    let d =
      new Date(
        startDate +
        "T00:00:00Z"
      );

    const end =
      new Date(
        endDate +
        "T00:00:00Z"
      );

    while (d <= end) {
      out.push(
        d.toISOString()
          .slice(0, 10)
      );

      d.setUTCDate(
        d.getUTCDate() + 1
      );
    }

    return out;
  }


  function dayWindow(
    dateString
  ) {
    const startTime =
      new Date(
        dateString +
        "T00:00:00" +
        EAT_OFFSET
      ).getTime();

    const endTime =
      new Date(
        dateString +
        "T23:59:59" +
        EAT_OFFSET
      ).getTime();

    if (
      !Number.isFinite(startTime) ||
      !Number.isFinite(endTime)
    ) {
      throw new Error(
        "Invalid date: " +
        dateString
      );
    }

    return {
      startTime,
      endTime
    };
  }


  function collectEvents(
    x,
    out = new Map()
  ) {
    if (Array.isArray(x)) {
      for (const v of x) {
        collectEvents(
          v,
          out
        );
      }

      return out;
    }

    if (
      x &&
      typeof x === "object"
    ) {
      if (
        x.eventId != null &&
        String(x.eventId)
          .startsWith(
            "sr:match:"
          ) &&
        x?.sport?.id ===
          SPORT_ID
      ) {
        const eventId =
          String(x.eventId);

        if (!out.has(eventId)) {
          out.set(
            eventId,
            x
          );
        }
      }

      for (
        const v
        of Object.values(x)
      ) {
        collectEvents(
          v,
          out
        );
      }
    }

    return out;
  }


  async function fetchPage(
    pageNum,
    startTime,
    endTime
  ) {
    const url =
      "factsCenter/eventResultList" +
      "?pageNum=" +
      pageNum +
      "&pageSize=" +
      PAGE_SIZE +
      "&sportId=" +
      encodeURIComponent(
        SPORT_ID
      ) +
      "&startTime=" +
      startTime +
      "&endTime=" +
      endTime;

    const startedAtUtc =
      new Date()
        .toISOString();

    try {
      const response =
        await fetch(
          url,
          {
            method: "GET",
            credentials: "include",
            cache: "no-store",
            headers: {
              "Accept":
                "application/json, text/plain, */*"
            }
          }
        );

      const text =
        await response.text();

      let json = null;

      try {
        json =
          JSON.parse(text);
      } catch (_) {}

      return {
        pageNum,
        startedAtUtc,

        finishedAtUtc:
          new Date()
            .toISOString(),

        httpStatus:
          response.status,

        ok:
          response.ok,

        finalUrl:
          response.url,

        textLength:
          text.length,

        bizCode:
          json?.bizCode ?? null,

        message:
          json?.message ?? null,

        totalNum:
          json?.data?.totalNum
          ?? null,

        payload:
          json
      };

    } catch (err) {
      return {
        pageNum,
        startedAtUtc,

        finishedAtUtc:
          new Date()
            .toISOString(),

        ok: false,

        error:
          String(err),

        payload:
          null
      };
    }
  }


  function downloadJson(
    filename,
    obj
  ) {
    const blob =
      new Blob(
        [
          JSON.stringify(
            obj,
            null,
            2
          )
        ],
        {
          type:
            "application/json;charset=utf-8"
        }
      );

    const url =
      URL.createObjectURL(
        blob
      );

    const a =
      document.createElement(
        "a"
      );

    a.href =
      url;

    a.download =
      filename;

    document.body
      .appendChild(a);

    a.click();

    a.remove();

    setTimeout(
      () =>
        URL.revokeObjectURL(
          url
        ),
      5000
    );
  }


  function loadProgress() {
    try {
      const raw =
        localStorage.getItem(
          PROGRESS_KEY
        );

      if (!raw) {
        return {
          version: VERSION,
          startDate:
            START_DATE,
          endDate:
            END_DATE,
          completedDates: []
        };
      }

      const p =
        JSON.parse(raw);

      if (
        p.version !== VERSION ||
        p.startDate !== START_DATE ||
        p.endDate !== END_DATE ||
        !Array.isArray(
          p.completedDates
        )
      ) {
        throw new Error(
          "Existing progress identity mismatch."
        );
      }

      return p;

    } catch (err) {
      throw new Error(
        "Unable to load progress: " +
        String(err)
      );
    }
  }


  function saveProgress(
    progress
  ) {
    localStorage.setItem(
      PROGRESS_KEY,
      JSON.stringify(
        progress
      )
    );
  }


  async function collectDay(
    targetDate
  ) {
    const {
      startTime,
      endTime
    } = dayWindow(
      targetDate
    );


    console.log(
      "----------------------------------------------------------------------------------------------------------------"
    );

    console.log(
      "COLLECTING DATE:",
      targetDate
    );

    console.log(
      "startTime:",
      startTime
    );

    console.log(
      "endTime  :",
      endTime
    );


    const first =
      await fetchPage(
        1,
        startTime,
        endTime
      );


    if (
      !first.ok ||
      first.bizCode !== 10000 ||
      !first.payload
    ) {
      throw new Error(
        "First page failed for " +
        targetDate
      );
    }


    const totalNum =
      Number(
        first.totalNum ?? 0
      );


    const pagesRequired =
      totalNum > 0
        ? Math.ceil(
            totalNum /
            PAGE_SIZE
          )
        : 1;


    if (
      pagesRequired >
      MAX_PAGES_PER_DAY
    ) {
      throw new Error(
        targetDate +
        " exceeds page safety limit: " +
        pagesRequired
      );
    }


    const rawPages =
      [first];

    const events =
      collectEvents(
        first.payload
      );

    const failures =
      [];


    for (
      let pageNum = 2;
      pageNum <= pagesRequired;
      pageNum++
    ) {
      await sleep(
        REQUEST_DELAY_MS
      );

      const page =
        await fetchPage(
          pageNum,
          startTime,
          endTime
        );

      rawPages.push(
        page
      );

      if (
        !page.ok ||
        page.bizCode !== 10000 ||
        !page.payload
      ) {
        failures.push({
          pageNum,
          httpStatus:
            page.httpStatus
            ?? null,

          bizCode:
            page.bizCode
            ?? null,

          message:
            page.message
            ?? null,

          error:
            page.error
            ?? null
        });

      } else {
        collectEvents(
          page.payload,
          events
        );
      }


      console.log(
        targetDate +
        ` page ${pageNum}/${pagesRequired}` +
        ` | unique=${events.size}` +
        ` | failures=${failures.length}`
      );
    }


    if (failures.length) {
      throw new Error(
        targetDate +
        " had page failures."
      );
    }


    const eventRows =
      [...events.entries()]
        .map(
          ([eventId, obj]) => ({
            eventId,
            resultObject:
              obj
          })
        )
        .sort(
          (a, b) =>
            String(
              a.eventId
            ).localeCompare(
              String(
                b.eventId
              )
            )
        );


    // Strict completeness check:
    // date API totalNum must equal
    // the unique vFootball event count.
    if (
      eventRows.length !==
      totalNum
    ) {
      throw new Error(
        targetDate +
        " completeness mismatch: " +
        `totalNum=${totalNum} ` +
        `unique=${eventRows.length}`
      );
    }


    const outOfWindow =
      [];

    const leagueCounts =
      {};

    const statusCounts =
      {};

    for (
      const row
      of eventRows
    ) {
      const obj =
        row.resultObject
        || {};

      const ts =
        obj.estimateStartTime;

      if (
        typeof ts !== "number" ||
        ts < startTime ||
        ts > endTime
      ) {
        outOfWindow.push(
          row.eventId
        );
      }


      const league =
        obj
          ?.sport
          ?.category
          ?.name
        ?? "UNKNOWN";

      leagueCounts[league] =
        (
          leagueCounts[league]
          ?? 0
        ) + 1;


      const statusKey =
        String(
          obj.status
        ) +
        "|" +
        String(
          obj.matchStatus
        );

      statusCounts[statusKey] =
        (
          statusCounts[
            statusKey
          ]
          ?? 0
        ) + 1;
    }


    if (outOfWindow.length) {
      throw new Error(
        targetDate +
        " has events outside requested EAT day: " +
        outOfWindow.length
      );
    }


    const completedAtUtc =
      new Date()
        .toISOString();


    const archive = {
      version:
        VERSION,

      mode:
        "READ_ONLY_RESTART_SAFE_DATE_RANGE_COLLECTION",

      targetDate,

      timezone:
        "EAT_UTC_PLUS_03",

      startTime,
      endTime,

      sportId:
        SPORT_ID,

      totalNumReported:
        totalNum,

      pagesRequired,

      pagesFetched:
        rawPages.length,

      failures,

      uniqueVirtualEvents:
        eventRows.length,

      leagueCounts,

      statusCounts,

      virtualEvents:
        eventRows,

      rawPages,

      safeguards: {
        sqliteWrites: 0,
        historicalImport:
          false,
        phase2Changed:
          false,
        bookmakerOddsReconstructed:
          false
      }
    };


    const stamp =
      completedAtUtc
        .replace(
          /[:.]/g,
          "-"
        );


    const filename =
      "VFA_date_results_" +
      targetDate +
      "_" +
      stamp +
      ".json";


    downloadJson(
      filename,
      archive
    );


    return {
      targetDate,
      totalNum,
      pagesRequired,
      uniqueVirtualEvents:
        eventRows.length,
      leagueCounts,
      statusCounts,
      filename
    };
  }


  async function main() {
    const dates =
      dateRange(
        START_DATE,
        END_DATE
      );


    const progress =
      loadProgress();


    const completed =
      new Set(
        progress.completedDates
      );


    console.log(
      "================================================================================================================"
    );

    console.log(
      "VIRTUAL_FOOTBALL_AUTO — RESTART-SAFE DATE RANGE COLLECTOR V1"
    );

    console.log(
      "================================================================================================================"
    );

    console.log(
      "Start date            :",
      START_DATE
    );

    console.log(
      "End date              :",
      END_DATE
    );

    console.log(
      "Dates in range        :",
      dates.length
    );

    console.log(
      "Already completed     :",
      completed.size
    );

    console.log(
      "Sport ID              :",
      SPORT_ID
    );

    console.log(
      "Request delay         :",
      REQUEST_DELAY_MS,
      "ms"
    );

    console.log(
      "Day delay             :",
      DAY_DELAY_MS,
      "ms"
    );

    console.log(
      "SQLite access         : NONE"
    );

    console.log(
      "Historical DB import  : NO"
    );

    console.log(
      "Phase-2 changed       : NO"
    );


    const runResults =
      [];


    for (
      let i = 0;
      i < dates.length;
      i++
    ) {
      const targetDate =
        dates[i];


      if (
        completed.has(
          targetDate
        )
      ) {
        console.log(
          "SKIP completed:",
          targetDate
        );

        continue;
      }


      try {
        const result =
          await collectDay(
            targetDate
          );

        runResults.push(
          result
        );


        completed.add(
          targetDate
        );


        progress.completedDates =
          [...completed]
            .sort();


        progress.lastCompletedAtUtc =
          new Date()
            .toISOString();


        saveProgress(
          progress
        );


        console.log(
          "DATE COMPLETE:",
          targetDate,
          "| events=",
          result.uniqueVirtualEvents,
          "| pages=",
          result.pagesRequired,
          "| file=",
          result.filename
        );


      } catch (err) {
        console.error(
          "DATE RANGE STOPPED ON ERROR:",
          targetDate,
          err
        );

        console.log(
          "Completed dates remain saved:",
          [...completed]
            .sort()
        );

        console.log(
          "STATUS: DATE_RANGE_COLLECTION_STOPPED_ON_ERROR"
        );

        return;
      }


      if (
        i < dates.length - 1
      ) {
        await sleep(
          DAY_DELAY_MS
        );
      }
    }


    window.__VFA_DATE_RANGE_V1__ = {
      version:
        VERSION,

      startDate:
        START_DATE,

      endDate:
        END_DATE,

      progressKey:
        PROGRESS_KEY,

      completedDates:
        [...completed]
          .sort(),

      runResults,

      safeguards: {
        sqliteWrites: 0,
        historicalImport:
          false,
        phase2Changed:
          false,
        bookmakerOddsReconstructed:
          false
      }
    };


    console.log("");
    console.log(
      "================================================================================================================"
    );

    console.log(
      "DATE RANGE COLLECTION COMPLETE"
    );

    console.log(
      "Dates expected        :",
      dates.length
    );

    console.log(
      "Dates completed       :",
      completed.size
    );

    console.log(
      "Completed dates       :",
      [...completed]
        .sort()
    );

    console.log(
      "Files downloaded      :",
      runResults.length
    );

    console.log(
      "SQLite writes         : 0"
    );

    console.log(
      "Phase-2 changed       : NO"
    );

    console.log(
      "STATUS                : DATE_RANGE_COLLECTION_COMPLETE"
    );

    console.log(
      "================================================================================================================"
    );
  }


  main();

})();
