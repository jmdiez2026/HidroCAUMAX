// Run with Node 18+ from the repository root: node --test tests/view3d_satellite.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {compileFunction} = require('node:vm');
const {inflateSync} = require('node:zlib');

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

test('The portable viewer compiles as one script with all satellite tools inlined', () => {
    const body = script('view3d.html').split('<script>')[1].split('</script>')[0];
    const code = body.replace(/@@VIEW_([A-Z]+)@@/g, (_, key) => script('view3d_'+key.toLowerCase()+'.js'));
    assert.ok(!code.includes('@@VIEW_'));
    assert.doesNotThrow(() => compileFunction(code));
});

test('Mean uses masked signed thousandths, including zero and both physical endpoints', () => {
    const values = Int16Array.of(-1000, 1000, 0, 500, -32768, 1001, -1001, 900);
    const mask = Uint8Array.of(1, 1, 1, 1, 1, 1, 1, 0);
    assert.equal(mean3dIndex(values, mask), 0.125);
    assert.equal(mean3dIndex(values, mask.fill(0)), null);
    assert.equal(mean3dIndex([-32768, -1001, 1001], [1, 1, 1]), null);
});

test('H40B and SSM weight only valid overlapping parts of the watershed, including dry zero', () => {
    const weights = Uint32Array.of(300, 100, 50, 0);
    const a = Int32Array.of(0, 100000, -32768, 0);
    const b = Int32Array.of(200000, 50000, 40000, 0);
    close(mean3dIndex(a, weights, 100000), 25);
    const rain = compare3dIndex(a, b, weights, 25, 1000, 200000);
    close(rain.ha, 1);
    close(rain.missing, .125);
    close(rain.a, 25);
    close(rain.b, 162.5);
    close(rain.delta, 137.5);
    assert.deepEqual(rain.groups.map(g => g.pct), [25, 0, 75]);
    const ssm = compare3dIndex(a, b, weights, 25, 5000, 100000);
    close(ssm.ha, .25);
    close(ssm.delta, -50);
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
    const codes = {nir: 'B08', red: 'B04', green: 'B03', blue: 'B02', swir16: 'B11', swir22: 'B12', scl: 'SCL'};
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

test('Catalogue validates the B12 asset when present and retains other products without B12', async () => {
    const missing = scene(day, 0), wrong = scene(day, 0, 'UL'), invalid = scene(day, 0, 'UN');
    delete missing.assets.swir22;
    wrong.assets.swir22.href = wrong.assets.swir16.href;
    invalid.assets.swir22['raster:bands'][0].scale = 0;
    const {search3dDates} = viewer(async () => page([missing, wrong, invalid]));
    assert.deepEqual(await search3dDates(bbox, day, 1, 0), [{date: day, cloud: 0, items: [missing]}]);
});

// A 4 × 1 footprint in the first block of a synthetic Sentinel-2 tile.
// Exercise the real header, resampling, mask and packing code in the browser script.
const terrain = {gridInfo: {width: 16, height: 4, gt: [500200, 5, 0, 4599800, 0, -5]},
    zones: {ndvi: {width: 8, height: 2}, ndmi: {width: 4, height: 1}}};
function tile(name) {
    const step = ['B11', 'B12', 'SCL'].includes(name) ? 20 : 10;
    const bits = name === 'SCL' ? 8 : 16, size = 128 * 128 * bits / 8;
    const bytes = Buffer.alloc(16384 + size);
    bytes.writeUInt16LE(0x4949);
    bytes.writeUInt16LE(42, 2);
    bytes.writeUInt32LE(8, 4);
    const fields = [[256, 109800 / step], [257, 109800 / step], [258, bits], [259, 1],
        [322, 128], [323, 128], [324, 16384], [325, size], [33550, [step, step, 0]],
        [33922, [0, 0, 0, 500000, 4600000, 0]], [34735, [1, 1, 0, 1, 3072, 0, 1, 32630]]];
    bytes.writeUInt16LE(fields.length, 8);
    fields.forEach(([tag, value], i) => {
        const p = 10 + 12 * i, list = Array.isArray(value);
        bytes.writeUInt16LE(tag, p);
        bytes.writeUInt16LE(list ? 12 : 4, p + 2);
        bytes.writeUInt32LE(list ? value.length : 1, p + 4);
        bytes.writeUInt32LE(list ? 1024 + i * 128 : value, p + 8);
        if (list) value.forEach((v, j) => bytes.writeDoubleLE(v, 1024 + i * 128 + j * 8));
    });
    const pixels = bits === 8 ? bytes.subarray(16384) : new Uint16Array(bytes.buffer, bytes.byteOffset + 16384);
    pixels.fill({SCL: 4, B08: 5000, B11: 3000, B12: 7000}[name] ?? 2500);
    if (name === 'SCL') pixels[10 * 128 + 11] = 9; // Cloud
    if (name === 'B12') {
        pixels[10 * 128 + 12] = 0; // NoData in B12 only
        pixels[10 * 128 + 13] = 2000;
    }
    return bytes;
}

test('NBR uses calibrated B08 and B12, excludes cloud and NoData, and keeps NDMI independent', async () => {
    const calls = new Set();
    const fetchScene = compileFunction(script('view3d_fetch.js') + '\nreturn fetch3dScene;',
        ['fetch', 'ImageData', 'document'])(
        async (url, opts) => {
            const name = path.basename(url, '.tif');
            calls.add(name);
            const [begin, end] = opts.headers.Range.match(/\d+/g).map(Number);
            return new Response(tile(name).subarray(begin, end + 1), {status: 206});
        },
        class {constructor(w, h) {this.data = new Uint8ClampedArray(w * h * 4);}},
        {createElement: () => ({getContext: () => ({putImageData() {}}), toDataURL: () => 'image,RGB'})}
    );
    const decode = img => {
        const data = inflateSync(Buffer.from(img.src, 'base64'));
        return Array.from({length: img.width * img.height}, (_, i) => data.readInt16LE(2 * i));
    };
    const data = scene(day, 0);
    data.properties['earthsearch:boa_offset_applied'] = false;
    const products = await fetchScene([data], terrain);
    assert.ok(calls.has('B12'));
    assert.equal(products.length, 5);
    assert.deepEqual([products[4].width, products[4].height], [4, 1]);
    assert.deepEqual(decode(products[4]), [-200, -32768, -32768, 600]);
    assert.deepEqual(decode(products[3]), [333, -32768, 333, 333]);
    calls.clear();
    delete data.assets.swir22;
    const legacy = await fetchScene([data], terrain);
    assert.ok(!calls.has('B12'));
    assert.deepEqual(legacy, [...products.slice(0, 4), null]);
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
