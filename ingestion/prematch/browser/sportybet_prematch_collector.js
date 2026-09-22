/*
VIRTUAL_FOOTBALL_AUTO
SportyBet Browser Prematch Collector
Version: 1.0

Purpose:
- Run inside Chrome DevTools Console while on SportyBet vFootball.
- Collect genuine current vFootball fixtures.
- Preserve exact eventId/gameId/kickoff.
- Preserve genuine SportyBet odds + source probabilities.
- Require canonical 23-quote structure.
- Exclude events already at/past kickoff.
- Download a JSON snapshot for the VFA prematch converter.

DO NOT modify this file between validation batches without
recording a new collector version.
*/

(async () => {
  const sleep = ms =>
    new Promise(resolve => setTimeout(resolve, ms));

  function xhrJSON(url) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();

      const startedAt =
        new Date().toISOString();

      xhr.open(
        'GET',
        url,
        true
      );

      xhr.onload = () => {
        if (xhr.status !== 200) {
          reject(
            new Error(
              `HTTP ${xhr.status}`
            )
          );
          return;
        }

        try {
          resolve({
            startedAt,
            finishedAt:
              new Date().toISOString(),
            url,
            rawText:
              xhr.responseText,
            json:
              JSON.parse(
                xhr.responseText
              )
          });
        } catch (err) {
          reject(err);
        }
      };

      xhr.onerror = () =>
        reject(
          new Error('XHR failed')
        );

      xhr.send();
    });
  }


  const base =
    '/api/ke/factsCenter/' +
    'pcUpcomingEvents' +
    '?sportId=sr%3Asport%3A202120001' +
    '&marketId=1%2C18' +
    '&pageSize=100' +
    '&option=1' +
    '&timeline=2';


  const pages = [];
  const rows = [];

  let page = 1;
  let totalNum = null;


  while (true) {
    const url =
      `${base}` +
      `&pageNum=${page}` +
      `&_t=${Date.now()}`;

    const response =
      await xhrJSON(url);

    if (
      response.json?.bizCode
      !== 10000
    ) {
      throw new Error(
        `Page ${page}: ` +
        `bizCode=` +
        `${response.json?.bizCode}`
      );
    }

    pages.push({
      pageNum: page,
      requestUrl: url,

      startedAtUTC:
        response.startedAt,

      finishedAtUTC:
        response.finishedAt,

      rawResponse:
        response.rawText
    });


    if (totalNum === null) {
      totalNum = Number(
        response.json?.data
          ?.totalNum || 0
      );
    }


    for (
      const tournament
      of (
        response.json?.data
          ?.tournaments || []
      )
    ) {

      for (
        const event
        of (
          tournament.events || []
        )
      ) {

        rows.push({
          tournamentName:
            tournament.name ?? null,

          tournamentId:
            tournament.id ?? null,

          event
        });
      }
    }


    const pageCount =
      Math.max(
        1,
        Math.ceil(
          totalNum / 100
        )
      );


    console.log(
      `Fetched page ` +
      `${page}/${pageCount}`
    );


    if (page >= pageCount) {
      break;
    }

    page++;

    await sleep(200);
  }


  /*
  Exact eventId is authoritative.
  Short gameId is NOT globally unique.
  */

  const unique =
    new Map();


  for (const row of rows) {
    unique.set(
      String(
        row.event.eventId
      ),
      row
    );
  }


  const captureMs =
    Date.now();

  const captureUTC =
    new Date(
      captureMs
    ).toISOString();


  const canonical = [];
  const noncanonical = [];
  const tooLate = [];


  const REQUIRED_TOTALS =
    '0.5,1.5,2.5,3.5,4.5,' +
    '5.5,6.5,7.5,8.5,9.5';


  for (
    const row
    of unique.values()
  ) {

    const event =
      row.event;

    const kickoff =
      Number(
        event.estimateStartTime
        || 0
      );


    /*
    Strict anti-leakage rule:
    capture must be before kickoff.
    */

    if (!(captureMs < kickoff)) {

      tooLate.push({
        gameId:
          String(event.gameId),

        eventId:
          String(event.eventId),

        home:
          event.homeTeamName,

        away:
          event.awayTeamName,

        kickoff
      });

      continue;
    }


    const markets =
      event.markets || [];

    let quoteCount = 0;
    let has1x2 = false;

    const totals = [];


    for (
      const market
      of markets
    ) {

      const outcomes =
        market.outcomes || [];

      quoteCount +=
        outcomes.length;


      if (
        String(market.id)
        === '1'
      ) {

        has1x2 =
          outcomes.length === 3;
      }


      if (
        String(market.id)
        === '18'
      ) {

        const match =
          String(
            market.specifier
            || ''
          ).match(
            /total=([0-9.]+)/
          );


        if (match) {
          totals.push(
            match[1]
          );
        }
      }
    }


    totals.sort(
      (a, b) =>
        Number(a) - Number(b)
    );


    const isCanonical =
      markets.length === 11 &&
      quoteCount === 23 &&
      has1x2 &&
      totals.join(',')
        === REQUIRED_TOTALS;


    const record = {

      tournamentName:
        row.tournamentName,

      tournamentId:
        row.tournamentId,

      gameId:
        String(event.gameId),

      eventId:
        String(event.eventId),

      homeTeamName:
        event.homeTeamName,

      awayTeamName:
        event.awayTeamName,

      estimateStartTime:
        kickoff,

      event
    };


    if (isCanonical) {
      canonical.push(
        record
      );
    } else {
      noncanonical.push(
        record
      );
    }
  }


  const report = {

    project:
      'VIRTUAL_FOOTBALL_AUTO',

    collectorVersion:
      'SPORTYBET_PREMATCH_BROWSER_V1',

    source:
      'SPORTYBET_BROWSER_PCUPCOMINGEVENTS',

    capturedAtUTC:
      captureUTC,

    capturedAtEpochMs:
      captureMs,

    apiTotalNum:
      totalNum,

    uniqueEventsReturned:
      unique.size,

    canonicalPrematchCount:
      canonical.length,

    noncanonicalCount:
      noncanonical.length,

    tooLateCount:
      tooLate.length,

    canonicalEvents:
      canonical,

    noncanonicalEvents:
      noncanonical,

    tooLateEvents:
      tooLate,

    rawApiPages:
      pages
  };


  console.log(
    '========================================'
  );

  console.log(
    'VFOOTBALL PREMATCH API CAPTURE COMPLETE'
  );

  console.log(
    'Collector version :',
    report.collectorVersion
  );

  console.log(
    'API total         :',
    totalNum
  );

  console.log(
    'Unique returned   :',
    unique.size
  );

  console.log(
    'Canonical future  :',
    canonical.length
  );

  console.log(
    'Noncanonical      :',
    noncanonical.length
  );

  console.log(
    'Too late          :',
    tooLate.length
  );

  console.log(
    'Capture UTC       :',
    captureUTC
  );

  console.log(
    '========================================'
  );


  if (
    noncanonical.length
  ) {
    console.table(
      noncanonical
    );
  }


  if (
    tooLate.length
  ) {
    console.table(
      tooLate
    );
  }


  window
    .__VFOOTBALL_PREMATCH_CAPTURE__
      = report;


  const stamp =
    captureUTC.replace(
      /[:.]/g,
      '-'
    );


  const blob =
    new Blob(
      [
        JSON.stringify(
          report,
          null,
          2
        )
      ],
      {
        type:
          'application/json'
      }
    );


  const anchor =
    document.createElement(
      'a'
    );


  const objectUrl =
    URL.createObjectURL(
      blob
    );


  anchor.href =
    objectUrl;

  anchor.download =
    `VFA_prematch_api_${stamp}.json`;


  document.body
    .appendChild(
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
