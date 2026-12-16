// Standalone Earth Search client for the local viewer. Calendar days are UTC,
// including when the user's clock crosses a daylight saving transition.
function catalog3dDay(day) {
    if (typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day)) {
        const ms = Date.parse(day + 'T00:00:00Z');
        if (Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === day) return ms;
    }
    throw new Error('Indica una fecha válida para Sentinel-2.');
}

function nearest3dDates(days, day) {
    const target = catalog3dDay(day);
    let before = null, exact = null, after = null;
    for (const entry of days) {
        if (entry.date === day) exact = entry;
        if (entry.date < day && (!before || entry.date > before.date)) before = entry;
        if (entry.date > day && (!after || entry.date < after.date)) after = entry;
    }
    // Keep references to the original records and prefer the earlier date in a tie.
    let nearest = exact || before || after;
    if (!exact && before && after && catalog3dDay(after.date) - target < target - catalog3dDay(before.date)) {
        nearest = after;
    }
    return {before, exact, after, nearest};
}

async function search3dDates(bbox, day, radius, cloud, signal) {
    signal?.throwIfAborted();
    if (!Array.isArray(bbox) || bbox.length !== 4 || !bbox.every(Number.isFinite) ||
        !(bbox[0] >= -180 && bbox[0] < bbox[2] && bbox[2] <= 180 &&
          bbox[1] >= -90 && bbox[1] < bbox[3] && bbox[3] <= 90)) {
        throw new Error('Extensión geográfica no válida para Sentinel-2.');
    }
    if (!Number.isInteger(radius) || radius < 1 || radius > 183 ||
        !Number.isFinite(cloud) || cloud < 0 || cloud > 100) {
        throw new Error('Elige entre 1 y 183 días y una nubosidad máxima del 0 al 100 %.');
    }
    const target = catalog3dDay(day);
    const dateAt = delta => new Date(target + delta * 86400000).toISOString().slice(0, 10);
    const first = dateAt(-radius), last = dateAt(radius);
    const endpoint = 'https://earth-search.aws.element84.com/v1/search';
    const bucket = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/';
    const bands = {red: 'B04', green: 'B03', blue: 'B02', nir: 'B08', swir16: 'B11', swir22: 'B12', scl: 'SCL'};
    const limit = 200, maxItems = 4000, maxBytes = 8 * 1024 * 1024;
    const params = new URLSearchParams({
        collections: 'sentinel-2-l2a', bbox: bbox.join(','), limit,
        datetime: first + 'T00:00:00Z/' + last + 'T23:59:59.999999Z',
        query: JSON.stringify({'eo:cloud_cover': {lte: cloud}}),
        // Keep the original STAC calibration, projection and pixel grid for each COG.
        fields: 'id,properties.datetime,properties.eo:cloud_cover,properties.grid:code,' +
            'properties.created,properties.earthsearch:boa_offset_applied,properties.proj:epsg,properties.proj:code,' +
            '-links,-geometry,-assets.*-jp2,-assets.nir0*,-assets.rededge*,-assets.preview,-assets.thumbnail,' +
            '-assets.*metadata,-assets.visual,-assets.snow,-assets.cloud,-assets.coastal,-assets.aot,-assets.wvp'
    });
    const excess = 'Demasiadas imágenes de Sentinel-2. Acorta el intervalo o reduce el límite de nubosidad.';
    const invalid = 'Earth Search no ha devuelto un catálogo de imágenes válido.';
    const pagination = 'Earth Search no permite completar esta consulta. Reduce el intervalo.';

    async function readPage() {
        const controller = new AbortController();
        const stop = () => controller.abort();
        signal?.addEventListener('abort', stop, {once: true});
        const timer = setTimeout(stop, 20000);
        try {
            const response = await fetch(endpoint + '?' + params, {
                headers: {Accept: 'application/geo+json'}, signal: controller.signal,
                credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer'
            });
            if (!response.ok) throw new Error('Earth Search ha devuelto el error HTTP ' + response.status + '.');
            if (!response.body) throw new Error(invalid);
            if (Number(response.headers.get('Content-Length')) > maxBytes) throw new Error(excess);
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let size = 0, text = '';
            while (true) {
                const {done, value} = await reader.read();
                if (done) break;
                size += value.byteLength;
                if (size > maxBytes) throw new Error(excess);
                text += decoder.decode(value, {stream: true});
            }
            const page = JSON.parse(text + decoder.decode());
            if (!Array.isArray(page?.features) || !Array.isArray(page.links ?? [])) throw new Error(invalid);
            return page;
        } catch (error) {
            signal?.throwIfAborted();
            if (controller.signal.aborted) throw new Error('Se ha agotado el tiempo de consulta de Sentinel-2.');
            if (error instanceof SyntaxError) throw new Error(invalid);
            if (error instanceof TypeError) throw new Error('No se pudo conectar con Earth Search. Comprueba la conexión.');
            throw error;
        } finally {
            clearTimeout(timer);
            signal?.removeEventListener('abort', stop);
            controller.abort();
        }
    }

    function usable(item) {
        const props = item?.properties;
        const cover = props?.['eo:cloud_cover'];
        if (item?.collection !== 'sentinel-2-l2a' || typeof item.id !== 'string' ||
            !/^S2[A-Z]_[A-Z0-9_]+_L2A$/.test(item.id) ||
            !Number.isFinite(cover) || cover < 0 || cover > cloud || !props['grid:code'] ||
            typeof props.datetime !== 'string' || !Number.isFinite(Date.parse(props.datetime))) return false;
        const date = props.datetime.slice(0, 10);
        if (date < first || date > last) return false;
        // Exclude JPEG2000-only records and mismatched or non-public assets.
        for (const [name, code] of Object.entries(bands)) {
            const asset = item.assets?.[name], band = asset?.['raster:bands']?.[0];
            // Older acquisitions without B12 are still valid for the other products.
            if (name === 'swir22' && !asset) continue;
            const url = asset?.href;
            if (typeof url !== 'string' || !url.startsWith(bucket) ||
                !/^\d{1,2}\/[A-Z]\/[A-Z]{2}\/\d{4}\/\d{1,2}\/S2[A-Z]_[A-Z0-9_]+_L2A\/\w+\.tif$/.test(url.slice(bucket.length)) ||
                !url.endsWith('/' + item.id + '/' + code + '.tif') || !band ||
                !Number.isFinite(band.scale ?? 0.0001) || (band.scale ?? 0.0001) <= 0 ||
                !Number.isFinite(band.offset ?? 0) || !Number.isFinite(band.nodata ?? 0)) return false;
        }
        return true;
    }

    const dates = new Map(), tokens = new Set();
    let total = 0;
    for (;;) {
        signal?.throwIfAborted();
        const page = await readPage();
        signal?.throwIfAborted();
        total += page.features.length;
        if (page.numberMatched > maxItems || total > maxItems || page.features.length > limit) throw new Error(excess);
        for (const item of page.features) {
            if (!usable(item)) continue;
            const props = item.properties, date = props.datetime.slice(0, 10);
            if (!dates.has(date)) dates.set(date, new Map());
            const views = dates.get(date);
            // Reprocessing can shift an acquisition by milliseconds. Keep the
            // latest processing per tile, minute and spacecraft, as in QGIS.
            const key = [props['grid:code'], props.datetime.slice(0, 16), item.id.slice(0, 3)].join('/');
            const previous = views.get(key);
            if (!previous || (props.created || '') > (previous.properties.created || '')) views.set(key, item);
        }
        // Earth Search may advertise another page after returning all matches.
        if (total === page.numberMatched) break;
        const more = page.links?.find(link => link?.rel === 'next');
        if (!more) {
            if (page.numberMatched > total) throw new Error(pagination);
            break;
        }
        if (total >= maxItems || tokens.size + 1 >= maxItems / limit) throw new Error(excess);
        // Never follow a server-supplied URL. Reuse just the cursor with the
        // fixed HTTPS endpoint and the original date, footprint and cloud filter.
        let next;
        try { next = new URL(more.href, endpoint); } catch { throw new Error(pagination); }
        const cursors = next.searchParams.getAll('next'), token = cursors[0];
        if ((more.method && more.method !== 'GET') || next.origin + next.pathname !== endpoint ||
            next.username || next.password || cursors.length !== 1 || !token || token.length > 1024 ||
            tokens.has(token)) throw new Error(pagination);
        tokens.add(token);
        params.set('next', token);
    }
    return [...dates.keys()].sort().map(date => {
        const items = [...dates.get(date).values()].sort((a, b) =>
            a.properties['eo:cloud_cover'] - b.properties['eo:cloud_cover'] || a.id.localeCompare(b.id));
        return {date, cloud: items[items.length - 1].properties['eo:cloud_cover'], items};
    });
}
