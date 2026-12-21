"""Build a reproducible plugin ZIP, optional verified Windows EXE and public index.

Uses only Python's standard library. It neither changes plugin sources nor
publishes anything. Archive entries keep the installed id ``caumax_consulta``.
An optional prebuilt NSIS installer is verified against this exact ZIP; it is
never rebuilt implicitly or assumed byte-reproducible across NSIS toolchains.
"""
from __future__ import annotations

import argparse
import ast
import configparser
import hashlib
import html
import json
import re
from pathlib import Path, PurePosixPath
import shutil
import stat
import xml.etree.ElementTree as ET
import zipfile

PLUGIN_ID = 'caumax_consulta'
DEFAULT_REPOSITORY = 'jmdiez2026/HidroCAUMAX'
DEFAULT_ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {'__pycache__', '.git', '.pytest_cache', '.mypy_cache'}
EXCLUDED_NAMES = {'.DS_Store', 'Thumbs.db'}
IMPROVED_FOLDER = 'ResolucionMejorada'
PO_FILENAME = 'Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif'
PO_CAUMAX_FILENAME = 'Po_Spain_CLC2000_500x500_30N_MITECO.tif'
PO_CAUMAX_PROVENANCE = 'Po_Spain_CLC2000_500x500_30N_MITECO.json'
BUNDLED_IMPROVED_FILES = frozenset({PO_FILENAME, PO_FILENAME + '.aux.xml',
                                   PO_CAUMAX_FILENAME, PO_CAUMAX_PROVENANCE})
VERSION_RE = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z')
REPOSITORY_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*\Z')


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def validate_repository(repository: str) -> str:
    if not REPOSITORY_RE.fullmatch(repository) or '..' in repository:
        raise ValueError('Repository must be a GitHub owner/name, without URL or traversal.')
    return repository


def read_metadata(source: Path) -> dict[str, str]:
    config = configparser.ConfigParser(interpolation=None, strict=True)
    config.read(source/'metadata.txt', encoding='utf-8-sig')
    if not config.has_section('general'):
        raise ValueError('metadata.txt requires a [general] section.')
    metadata = dict(config['general'])
    for key in ('name', 'description', 'version', 'author'):
        if not metadata.get(key, '').strip():
            raise ValueError('Missing plugin metadata: '+key)
    if not VERSION_RE.fullmatch(metadata['version']):
        raise ValueError('Plugin version must be a plain major.minor.patch.')
    for key, expected in (('qgisminimumversion', '3.34'), ('qgismaximumversion', '3.99')):
        if metadata.get(key) != expected:
            raise ValueError(f'{key} must remain {expected}.')
    if metadata.get('experimental') not in ('True', 'False'):
        raise ValueError('experimental must explicitly be True or False.')
    icon = metadata.get('icon', '').strip()
    if icon:
        # QGIS's installed-plugin browser resolves this path within the ZIP.
        # The public repository index uses the immutable release-tag URL.
        if (not re.fullmatch(r'assets/[A-Za-z0-9_.-]+\.(?:png|svg)', icon)
                or not (source / icon).is_file()):
            raise ValueError('Plugin icon must be a bundled PNG/SVG inside assets/.')
    return metadata


def source_files(source: Path) -> dict[str, Path]:
    if source.is_symlink() or source.name != PLUGIN_ID or not source.is_dir():
        raise ValueError('Source must be the real caumax_consulta directory.')
    root = source.resolve()
    result = {}
    for path in sorted(source.rglob('*')):
        relative = path.relative_to(source)
        if any(part in EXCLUDED_PARTS for part in relative.parts):
            continue
        if path.is_symlink():
            raise ValueError('Symbolic links are not allowed in a plugin package: '+str(relative))
        if not path.is_file() or path.name in EXCLUDED_NAMES or path.suffix in ('.pyc', '.pyo'):
            continue
        if not path.resolve().is_relative_to(root):
            raise ValueError('Plugin source escaped the package directory.')
        if (relative.parts[0].casefold() == IMPROVED_FOLDER.casefold()
                and (len(relative.parts) != 2 or relative.parts[0] != IMPROVED_FOLDER
                     or relative.name not in BUNDLED_IMPROVED_FILES)):
            raise ValueError('ResolucionMejorada must contain only the bundled P0 '
                             'sources and their companion files; unexpected file: ' + str(relative))
        if any(part.startswith('.') for part in relative.parts):
            raise ValueError('Unexpected hidden file in plugin source: '+str(relative))
        if ('caumax' in (part.casefold() for part in relative.parts[:-1])
                or re.fullmatch(r'caumax[^/]*\.zip|official_caumax\.py', path.name, re.IGNORECASE)):
            raise ValueError('CAUMAX must be installed separately: ' + str(relative))
        if path.suffix.casefold() == '.zip' and zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as nested:
                if any(name.casefold().endswith('/caumax/metadata.txt')
                       for name in ('/' + entry for entry in nested.namelist())):
                    raise ValueError('CAUMAX must be installed separately: ' + str(relative))
        name = PLUGIN_ID+'/'+relative.as_posix()
        if path.suffix == '.py':
            ast.parse(path.read_text(encoding='utf-8-sig'), filename=relative.as_posix())
        result[name] = path
    if not {PLUGIN_ID+'/metadata.txt', PLUGIN_ID+'/__init__.py'} <= result.keys():
        raise ValueError('Plugin entry point and metadata.txt are required.')
    if not {PLUGIN_ID+'/'+IMPROVED_FOLDER+'/'+name
            for name in BUNDLED_IMPROVED_FILES} <= result.keys():
        raise ValueError('ResolucionMejorada requires both bundled P0 TIFFs and their companion files.')
    if PLUGIN_ID+'/climate_cedex.py' in result:
        validate_climate_catalogue(source, result)
    return result


def validate_climate_catalogue(source: Path, files: dict[str, Path]) -> None:
    """Never distribute the offline Ccc module without all verified sources."""
    for complete in (False, True):
        _validate_climate_catalogue(source, files, complete)
    if PLUGIN_ID + '/climate_coverage.py' in files:
        _validate_climate_extension(source, files)


def _validate_climate_extension(source: Path, files: dict[str, Path]) -> None:
    folder = source / 'data/climate_cedex/completed'
    try:
        document = json.loads((folder / 'catalogue.json').read_text(encoding='utf-8'))
        originals = json.loads((folder.parent / 'all_mean/catalogue.json').read_text(encoding='utf-8'))
        expected = {(r['rcp'], r['horizon'], r['period']): r for r in originals['rasters']}
        found = set()
        required = [(document['mask_path'], document['mask_sha256'])]
        for r in document['rasters']:
            key = (r['rcp'], r['horizon'], r['period'])
            if (key in found or key not in expected or r['official_sha256'] != expected[key]['sha256']
                    or r['method'] not in ('ordinary_kriging', 'regression_kriging_altitude')):
                raise ValueError('Invalid climate extension provenance.')
            found.add(key)
            required.extend([(r['path'], r['sha256']), (r['model_sd_path'], r['model_sd_sha256'])])
        if found != set(expected) or document['schema_version'] != 1 or document['native_cells_without_rate'] != 0:
            raise ValueError('Incomplete climate extension.')
        for relative, digest in required:
            if PurePosixPath(relative).name != relative:
                raise ValueError('Invalid climate extension path.')
            path = folder / relative
            name = PLUGIN_ID + '/' + path.relative_to(source).as_posix()
            if name not in files or files[name] != path or sha256(path) != digest:
                raise ValueError('Missing or changed climate extension: ' + relative)
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError('The offline climate extension or its provenance is invalid.') from error


def _validate_climate_catalogue(source: Path, files: dict[str, Path], complete: bool) -> None:
    folder = source / 'data' / 'climate_cedex'
    if complete:
        folder = folder / 'all_mean'
    manifest = folder / 'catalogue.json'
    if not manifest.is_file():
        raise ValueError('The offline CEDEX climate catalogue is missing.')
    document = json.loads(manifest.read_text(encoding='utf-8'))
    records = document.get('rasters', [])
    expected = {(rcp, horizon, period)
                for rcp in ('RCP4.5', 'RCP8.5')
                for horizon in ('2011-2040', '2041-2070', '2071-2100')
                for period in (10, 100, 500, 1000)}
    if document.get('schema_version') != 1 or not isinstance(records, list):
        raise ValueError('The offline CEDEX climate catalogue format is invalid.')
    found = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError('The offline CEDEX climate catalogue entry is invalid.')
        key = (record.get('rcp'), record.get('horizon'), record.get('period'))
        if key not in expected or key in found:
            raise ValueError('The offline CEDEX climate catalogue has an invalid or duplicate combination.')
        found.add(key)
        relative = record.get('path', '')
        rcp, horizon, period = key
        year = {'2011-2040': '2020', '2041-2070': '2050', '2071-2100': '2080'}[horizon]
        expected_name = 'asr' + rcp[3:].replace('.', '') + year + (
            '1_3' if period == 1000 else str(period)) + ('i' if complete else '') + '.tif'
        if relative != expected_name:
            raise ValueError('The offline CEDEX climate raster filename is invalid.')
        path = folder / relative
        name = PLUGIN_ID + '/data/climate_cedex/' + ('all_mean/' if complete else '') + relative
        checksum = record.get('sha256', '')
        if (name not in files or files[name] != path or
                not re.fullmatch(r'[0-9a-f]{64}', str(checksum)) or sha256(path) != checksum):
            raise ValueError('The offline CEDEX climate raster is missing or changed: ' + relative)
        for kind in ('prj', 'metadata'):
            provenance = record.get('source', {})
            relative_source = provenance.get(kind + '_path', '')
            source_path = folder / relative_source
            source_name = PLUGIN_ID + '/' + source_path.relative_to(source).as_posix()
            if (source_name not in files or files[source_name] != source_path
                    or sha256(source_path) != provenance.get(kind + '_sha256')):
                raise ValueError('The offline CEDEX climate provenance is missing or changed: ' + relative_source)
    if found != expected:
        raise ValueError('The offline CEDEX climate catalogue requires all 24 combinations.')


def validate_zip(path: Path, files: dict[str, Path]) -> None:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError('ZIP contains duplicate member names.')
        for member in archive.infolist():
            name = member.filename
            parts = PurePosixPath(name).parts
            if ('\\' in name or ':' in name or name.startswith('/') or '..' in parts
                    or not parts or parts[0] != PLUGIN_ID or member.is_dir()
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError('Unsafe or unexpected ZIP member: '+name)
        if set(names) != set(files):
            raise ValueError('ZIP file list does not match the plugin source exactly.')
        if archive.testzip() is not None:
            raise ValueError('ZIP CRC validation failed.')
        for name, source in files.items():
            if archive.getinfo(name).file_size != source.stat().st_size:
                raise ValueError('ZIP member size differs from source: '+name)
            if archive.read(name) != source.read_bytes():
                raise ValueError('ZIP content differs from plugin source: '+name)


def write_zip(path: Path, files: dict[str, Path]) -> None:
    # Stable order, timestamp and permissions make repeated builds reproducible.
    # ZIP_STORED also avoids differing deflate streams across Windows/Linux
    # zlib versions; this small plugin stays byte-identical on both platforms.
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_STORED) as archive:
        for name, source in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_STORED)


def repository_xml(metadata: dict[str, str], repository: str, tag: str, filename: str) -> bytes:
    base = 'https://github.com/'+repository
    root = ET.Element('plugins')
    plugin = ET.SubElement(root, 'pyqgis_plugin', name=metadata['name'], version=metadata['version'])
    values = {'description': metadata['description'], 'about': metadata.get('about', metadata['description']),
        'version': metadata['version'], 'qgis_minimum_version': '3.34', 'qgis_maximum_version': '3.99',
        'homepage': metadata.get('homepage', base), 'repository': metadata.get('repository', base),
        'tracker': metadata.get('tracker', base+'/issues'), 'author_name': metadata['author'],
        'email': metadata.get('email', ''), 'download_url': f'{base}/releases/download/{tag}/{filename}',
        # QGIS 3.44 derives the package id from file_name.partition('.')[0].
        # Keep this stable even though the GitHub asset has a versioned name.
        'file_name': PLUGIN_ID+'.zip', 'experimental': metadata['experimental'], 'deprecated': 'False',
        'category': metadata.get('category', 'Raster'),
        'tags': metadata.get('tags', 'hidrologia,cuencas,caumax')}
    if metadata.get('icon'):
        # QGIS repository browsers need an absolute URL, while the installed
        # plugin's metadata.txt intentionally uses a local relative path.
        values['icon'] = (f'https://raw.githubusercontent.com/{repository}/{tag}/'
                          f'src/caumax_consulta/{metadata["icon"]}')
    for key, value in values.items():
        ET.SubElement(plugin, key).text = value
    ET.indent(root, space='  ')
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)+b'\n'


def _attach_installer(installer: Path, installer_manifest: Path, package: Path,
                      manifest: dict, output: Path) -> dict:
    """Bind an independently built EXE to the ZIP and its versioned build inputs."""
    if installer.is_symlink() or installer_manifest.is_symlink():
        raise ValueError('Installer inputs must be real files, not symbolic links.')
    raw = installer_manifest.read_bytes()
    document = json.loads(raw.decode('utf-8'))
    expected = 'HidroCAUMAX_v'+manifest['version'].replace('.', '_')+'_Setup.exe'
    if not isinstance(document, dict) or document.get('installer') != expected or installer.name != expected:
        raise ValueError('Installer filename must match the release version.')
    # Imported only on the optional Windows path: old ZIP-only releases and
    # their pinned builders remain usable without NSIS or an extractor.
    from build_windows_installer import verify_installer
    verify_installer(installer, document, package, manifest, source_root=DEFAULT_ROOT)
    if not isinstance(document.get('build_sources'), dict) or not document['build_sources']:
        raise ValueError('Installer manifest must identify its versioned build sources.')
    target, proof = output/expected, output/'installer_manifest.json'
    if target.is_symlink() or proof.is_symlink():
        raise ValueError('Installer output files must not be symbolic links.')
    if installer.resolve() != target.resolve():
        shutil.copyfile(installer, target)
    proof.write_bytes(raw)
    if sha256(target) != document['sha256'] or target.stat().st_size != document['bytes']:
        raise ValueError('Installer changed while preparing the release bundle.')
    return dict(package=expected, sha256=document['sha256'], bytes=document['bytes'],
        manifest=proof.name, manifest_sha256=sha256(proof),
        payload_sha256=manifest['sha256'], nsis_version=document['nsis_version'],
        download_url=f"https://github.com/{manifest['repository']}/releases/download/{manifest['tag']}/{expected}")


def build(source: Path, output: Path, tag: str | None = None,
          repository: str = DEFAULT_REPOSITORY, reuse_zip: Path | None = None,
          installer: Path | None = None, installer_manifest: Path | None = None) -> dict:
    if (installer is None) != (installer_manifest is None):
        raise ValueError('Provide both --installer and --installer-manifest, or neither.')
    repository = validate_repository(repository)
    if source.is_symlink():
        raise ValueError('Plugin source directory must not be a symbolic link.')
    source, output = source.resolve(), output.resolve()
    if output == source or output.is_relative_to(source):
        raise ValueError('Build output must be outside plugin source.')
    metadata = read_metadata(source)
    version = metadata['version']
    # Public reset v1.0; technical package metadata stays 1.0.0.
    expected_tag = 'v1.0' if version == '1.0.0' else 'v'+version
    if tag is not None and tag != expected_tag:
        raise ValueError(f'Tag {tag!r} does not match metadata version {expected_tag}.')
    tag = expected_tag
    files = source_files(source)
    filename = 'HidroCAUMAX_v'+version.replace('.', '_')+'.zip'
    output.mkdir(parents=True, exist_ok=True)
    package = output/filename
    if reuse_zip:
        validate_zip(reuse_zip, files)
        if reuse_zip.resolve() != package:
            shutil.copyfile(reuse_zip, package)
    else:
        write_zip(package, files)
    validate_zip(package, files)
    xml = repository_xml(metadata, repository, tag, filename)
    parsed = ET.fromstring(xml)
    plugin = parsed.find('pyqgis_plugin')
    assert plugin.findtext('file_name').partition('.')[0] == PLUGIN_ID
    (output/'plugins.xml').write_bytes(xml)
    owner, repo_name = repository.split('/')
    index_url = f'https://{owner}.github.io/{repo_name}/plugins.xml'
    manifest = dict(version=version, tag=tag, plugin_id=PLUGIN_ID,
        display_name=metadata['name'], repository=repository, qgis_minimum_version='3.34',
        qgis_maximum_version='3.99', experimental=metadata['experimental']=='True', package=filename,
        sha256=sha256(package), bytes=package.stat().st_size,
        index_url=index_url, download_url=plugin.findtext('download_url'),
        source_files={name:sha256(path) for name,path in sorted(files.items())})
    # The update feed and filenames always use the monotonically increasing
    # package version. Release notes may use a separate public edition.
    public_version = metadata.get('public_version', version)
    if not VERSION_RE.fullmatch(public_version):
        raise ValueError('Public version must be a plain major.minor.patch.')
    if public_version != version:
        manifest['public_version'] = public_version
    checksum_names = [filename, 'plugins.xml']
    if installer is not None:
        manifest['windows_installer'] = _attach_installer(
            installer, installer_manifest, package, manifest, output)
        checksum_names.extend((manifest['windows_installer']['package'], 'installer_manifest.json'))
    checksums = ''.join(f'{sha256(output/name)}  {name}\n' for name in checksum_names)
    (output/'SHA256SUMS.txt').write_text(checksums, encoding='ascii', newline='\n')
    (output/'release_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    channel = 'experimental' if manifest['experimental'] else 'estable'
    changelog = source/'CHANGELOG.md'
    changes = changelog.read_text(encoding='utf-8') if changelog.is_file() else ''
    # Show only this edition's entry on GitHub.
    header = re.search(r'(?m)^# HidroCAUMAX ' + re.escape(public_version) + r'(?=[ \t]|$)', changes)
    changes = changes[header.start():].partition('\n# HidroCAUMAX ')[0] if header else ''
    # Keep room for installation and integrity information in the release body.
    if len(changes.encode('utf-8')) > 100000:
        changes = f'Historial completo en [CHANGELOG.md](https://github.com/{repository}/blob/{tag}/src/{PLUGIN_ID}/CHANGELOG.md).'
    public_version = tag if tag == 'v1.0' else public_version
    dependency = 'Instala y activa CAUMAX 3.0 por separado en el mismo perfil de QGIS.'
    notes = (f'HidroCAUMAX {public_version} para QGIS 3.34–3.99.\n\n'
        f'Canal {channel}. {dependency}\n\n'
        + (changes.strip()+'\n\n' if changes else '') +
        f'Repositorio QGIS: {index_url}\n\n'
        f'Instalación manual: {filename}, sin descomprimir.\n\n'
        f'SHA-256: {manifest["sha256"]}\n')
    if 'windows_installer' in manifest:
        windows = manifest['windows_installer']
        notes += (f'\nInstalador de Windows: [{windows["package"]}]({windows["download_url"]}).\n\n'
                  f'SHA-256 del EXE: {windows["sha256"]}\n')
    (output/'release_notes.md').write_text(notes, encoding='utf-8', newline='\n')
    site = output/'site'
    site.mkdir(exist_ok=True)
    (site/'plugins.xml').write_bytes(xml)
    (site/'.nojekyll').write_bytes(b'')
    (site/'SHA256SUMS.txt').write_text(checksums, encoding='ascii', newline='\n')
    page = f'''<!doctype html>
<html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>HidroCAUMAX — repositorio QGIS</title>
<main style="max-width:52rem;margin:3rem auto;padding:0 1rem;font:1.1rem/1.6 system-ui">
<h1>HidroCAUMAX {html.escape(public_version)}</h1>
<p>Canal {channel} para QGIS 3.34–3.99. {dependency}</p>
<p>Añade este repositorio desde Complementos → Administrar e instalar complementos → Configuración:</p>
<p><a href="plugins.xml">{html.escape(index_url)}</a></p>
{'<p>Activa «Mostrar también los complementos experimentales» para que aparezca.</p>' if manifest['experimental'] else '<p>Con el repositorio habilitado, QGIS puede comprobar las nuevas versiones del complemento.</p>'}
<p><a href="{html.escape(manifest['download_url'],quote=True)}">Descargar ZIP instalable</a> ·
<a href="https://github.com/{html.escape(repository,quote=True)}">Código y documentación</a></p>
<p>Identificador del complemento: <code>caumax_consulta</code>.</p>
<p>SHA-256 del ZIP: <code style="overflow-wrap:anywhere">{manifest['sha256']}</code></p>
</main></html>
'''
    if 'windows_installer' in manifest:
        windows = manifest['windows_installer']
        installer_html = (
            f'<p><a href="{html.escape(windows["download_url"],quote=True)}">Descargar instalador de Windows (.exe)</a></p>\n'
            f'<p>SHA-256 del EXE: <code style="overflow-wrap:anywhere">{windows["sha256"]}</code> · '
            '<a href="SHA256SUMS.txt">Sumas SHA-256 de la publicación</a></p>\n')
        page = page.replace('</main></html>', installer_html+'</main></html>')
    (site/'index.html').write_text(page,encoding='utf-8',newline='\n')
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=DEFAULT_ROOT/'src'/PLUGIN_ID)
    parser.add_argument('--output',type=Path,default=DEFAULT_ROOT/'dist')
    parser.add_argument('--tag',help='Must equal v plus metadata.txt version.')
    parser.add_argument('--repository',default=DEFAULT_REPOSITORY)
    parser.add_argument('--reuse-zip',type=Path,help='Preserve an existing ZIP only if every source byte matches.')
    parser.add_argument('--installer',type=Path,help='Attach a prebuilt Windows EXE verified against the same ZIP.')
    parser.add_argument('--installer-manifest',type=Path,help='Manifest produced by build_windows_installer.py; requires --installer.')
    args = parser.parse_args()
    manifest = build(args.source,args.output,args.tag,args.repository,args.reuse_zip,
                     args.installer,args.installer_manifest)
    print(json.dumps({k:v for k,v in manifest.items() if k!='source_files'},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()

