// Run with Node 18+ from the repository root: node --test tests/view3d_satellite.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {compileFunction} = require('node:vm');

// Evaluate the actual browser scripts. A lexical fetch stub prevents network I/O.
const assets = path.join(__dirname, '..', 'src', 'caumax_consulta', 'assets');
const script = name => fs.readFileSync(path.join(assets, name), 'utf8');
const viewer = compileFunction([
    script('view3d_catalog.js'), script('view3d_stats.js'),
    'return {nearest3dDates, search3dDates, mean3dIndex, compare3dIndex};'
].join('\n'), ['fetch']);
const {nearest3dDates, mean3dIndex, compare3dIndex} = viewer();
const close = (value, expected) => assert.ok(Math.abs(value - expected) < 1e-10,
    String(value) + ' differs from ' + expected);

test('Mean uses masked signed thousandths, including zero and both physical endpoints', () => {
    const values = Int16Array.of(-1000, 1000, 0, 500, -32768, 1001, -1001, 900);
    const mask = Uint8Array.of(1, 1, 1, 1, 1, 1, 1, 0);
    assert.equal(mean3dIndex(values, mask), 0.125);
    assert.equal(mean3dIndex(values, mask.fill(0)), null);
    assert.equal(mean3dIndex([-32768, -1001, 1001], [1, 1, 1]), null);
});

test('Change classes include ±tolerance in stable and ±2 in extremes, with areas in hectares', () => {
    const a = Int16Array.of(1000, -1000, 120, 120, 120, 120, -32768, 1001, 500, 1000);
    const b = Int16Array.of(-1000, 1000, 69, 70, 170, 171, 800, 400, 0, -1001);
    const mask = Uint8Array.of(1, 1, 1, 1, 1, 1, 1, 1, 0, 1);
    // Valid differences are -2000, +2000, -51, -50, +50 and +51.
    const result = compare3dIndex(a, b, mask, 20 * 20, 50);
    assert.equal(result.total, 9);
    assert.equal(result.count, 6);
    close(result.ha, 0.24);
    close(result.missing, 0.12);
    close(result.coverage, 100 * 6 / 9);
    for (const group of result.groups) {
        assert.equal(group.cells, 2);
        close(group.ha, 0.08);
        close(group.pct, 100 / 3);
    }
    assert.deepEqual(compare3dIndex(a, b, mask, 400, 2000).groups.map(g => g.cells), [0, 6, 0]);
});

test('Change uses only common valid cells and computes B minus A at zero tolerance', () => {
    const result = compare3dIndex([400, 200, -200, 300, -32768, -950],
        [100, 200, 300, 900, -800, -32768], [1, 1, 1, 1, 1, 1], 100, 0);
    assert.equal(result.a, 0.175);
    assert.equal(result.b, 0.375);
    assert.equal(result.delta, 0.2);
    assert.deepEqual(result.groups, [
        {cells: 1, ha: 0.01, pct: 25}, {cells: 1, ha: 0.01, pct: 25}, {cells: 2, ha: 0.02, pct: 50}
    ]);
});

test('All missing or empty basin returns no statistics, never a false zero change', () => {
    for (const mask of [[1, 1], [0, 0]]) {
        const result = compare3dIndex([-32768, 0], [0, -32768], mask, 25, 50);
        assert.equal(result.count, 0);
        assert.equal(result.ha, 0);
        assert.equal(result.coverage, 0);
        assert.equal(result.missing, mask[0] ? 0.005 : 0);
        assert.deepEqual([result.a, result.b, result.delta], [null, null, null]);
        assert.deepEqual(result.groups, Array(3).fill({cells: 0, ha: 0, pct: null}));
    }
    assert.throws(() => compare3dIndex([0], [], [1], 100, 20));
    for (const [area, tolerance] of [[0, 10], [NaN, 10], [100, -1], [100, 0.1], [100, 2001]]) {
        assert.throws(() => compare3dIndex([0], [0], [1], area, tolerance));
    }
});

test('UTC date selection preserves unsorted records, exact match, strict neighbours and earlier tie', () => {
    const before = {date: '2024-02-28', cloud: 5}, exact = {date: '2024-02-29'};
    const after = {date: '2024-03-01'}, later = {date: '2024-03-06'};
    const days = [later, after, before];
    assert.deepEqual(nearest3dDates([...days, exact], exact.date), {before, exact, after, nearest: exact});
    assert.deepEqual(nearest3dDates(days, exact.date), {before, exact: null, after, nearest: before});
    assert.equal(nearest3dDates(days, '2024-03-04').nearest, later);
    assert.deepEqual(nearest3dDates(days, '2024-01-01'), {before: null, exact: null, after: before, nearest: before});
    assert.deepEqual(nearest3dDates(days, '2025-01-01'), {before: later, exact: null, after: null, nearest: later});
    assert.deepEqual(nearest3dDates([], exact.date), {before: null, exact: null, after: null, nearest: null});
    assert.throws(() => nearest3dDates([], '2025-02-29'));
});

const bbox = [-4.84, 41.62, -4.71, 41.69], day = '2024-03-31';
const endpoint = 'https://earth-search.aws.element84.com/v1/search';
const page = (features, links = [], numberMatched) =>
    new Response(JSON.stringify({features, links, numberMatched}));
const next = href => [{rel: 'next', href}];

function scene(date, cloud, tile = 'UM') {
    const id = 'S2B_30T' + tile + '_' + date.replaceAll('-', '') + '_0_L2A';
    const folder = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/30/T/' +
        tile + '/2024/' + Number(date.slice(5, 7)) + '/' + id + '/';
    const codes = {nir: 'B08', red: 'B04', green: 'B03', blue: 'B02', swir16: 'B11', scl: 'SCL'};
    const assets = {};
    for (const [key, code] of Object.entries(codes)) {
        assets[key] = {href: folder + code + '.tif', 'raster:bands': [{scale: 0.0001, offset: -0.1, nodata: 0}]};
    }
    return {id, collection: 'sentinel-2-l2a', assets, properties: {
        datetime: date + 'T11:19:36.157Z', created: '2024-04-04T12:00:00Z',
        'eo:cloud_cover': cloud, 'grid:code': 'MGRS-30T' + tile, 'earthsearch:boa_offset_applied': true
    }};
}

test('Catalogue uses inclusive UTC days and cloud limit, groups tiles and retains original calibration', async () => {
    const clear = scene(day, 0), edge = scene(day, 25, 'UL'), earlier = scene('2024-03-30', 5);
    const old = scene(day, 20);
    old.properties.created = '2024-04-01T10:00:00Z';
    const requests = [];
    const {search3dDates} = viewer(async (url, options) => {
        assert.equal(options.redirect, 'error');
        const request = new URL(url);
        assert.equal(request.origin + request.pathname, endpoint);
        requests.push(request.searchParams);
        if (requests.length === 1) return page([edge, old, scene('2024-04-01', 25.01)],
            next('?next=second&bbox=invalid'), 6);
        return page([clear, earlier, scene('2024-03-29', 1)], [], 6);
    });
    const data = await search3dDates(bbox, day, 1, 25);
    assert.equal(requests.length, 2);
    for (const params of requests) {
        assert.equal(params.get('bbox'), bbox.join(','));
        assert.equal(params.get('datetime'), '2024-03-30T00:00:00Z/2024-04-01T23:59:59.999999Z');
        assert.deepEqual(JSON.parse(params.get('query')), {'eo:cloud_cover': {lte: 25}});
    }
    assert.equal(requests[1].get('next'), 'second');
    assert.deepEqual(data, [
        {date: earlier.properties.datetime.slice(0, 10), cloud: 5, items: [earlier]},
        {date: day, cloud: 25, items: [clear, edge]}
    ]);
});

test('Cloud-free searches exclude missing bands, unrelated URLs and invalid calibration', async () => {
    const clear = scene(day, 0), missing = scene(day, 0), foreign = scene(day, 0), bad = scene(day, 0);
    delete missing.assets.swir16;
    foreign.assets.blue.href = 'https://invalid.example/B02.tif';
    bad.assets.nir['raster:bands'][0].scale = 0;
    const {search3dDates} = viewer(async () => page([missing, foreign, bad, scene(day, 0.01), clear]));
    assert.deepEqual(await search3dDates(bbox, day, 1, 0), [{date: day, cloud: 0, items: [clear]}]);
});

test('Catalogue rejects external pagination, repeated cursors, excessive matches and oversized bodies', async () => {
    for (const [response, expected] of [
        [() => page([], next('https://invalid.example/?next=other')), 1],
        [() => page([], next('?next=same')), 2],
        [() => page([], [], 4001), 1],
        [() => new Response('{"features":[]}', {headers: {'Content-Length': '8388609'}}), 1]
    ]) {
        let requests = 0;
        const {search3dDates} = viewer(async () => { requests++; return response(); });
        await assert.rejects(search3dDates(bbox, day, 1, 100), /consulta|Demasiadas/);
        assert.equal(requests, expected);
    }
});

test('Cancellation stops a pending request and a pre-cancelled search issues no request', async () => {
    const controller = new AbortController();
    let requests = 0;
    const {search3dDates} = viewer((url, {signal}) => new Promise((resolve, reject) => {
        requests++;
        signal.addEventListener('abort', () => reject(signal.reason), {once: true});
    }));
    const search = () => search3dDates(bbox, day, 5, 100, controller.signal);
    const pending = search();
    controller.abort();
    await assert.rejects(pending, {name: 'AbortError'});
    await assert.rejects(search(), {name: 'AbortError'});
    assert.equal(requests, 1);
});
