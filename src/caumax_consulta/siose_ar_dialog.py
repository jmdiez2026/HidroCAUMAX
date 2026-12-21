"""Supervised alternative P0 computation in both basin dialogs."""
from pathlib import Path
import json
import hashlib
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QLabel, QLineEdit, QMessageBox, QProgressDialog, QTableWidget, QTableWidgetItem, QVBoxLayout)
from qgis.core import QgsApplication, QgsTask
from .siose_ar import make_cover, propose, RULES, NAMES, ATTRS, CROPS, POOL_GUIDANCE, SALT_GUIDANCE, GREEN_GUIDANCE, RAIL_GUIDANCE, candidate_keys, conflicts, crop_group
from .po_soil import calculate as calculate_soil, inputs as soil_inputs, normalise_choice
from .siose_ar import (VEGETATION_GUIDANCE, WOODY_GUIDANCE, abandoned_woody_crop,
    ASSOCIATED_CROPS, ASSOCIATION_GUIDANCE, UNKNOWN_ABANDONMENT_GUIDANCE,
    woody_association, unidentified_abandoned_crop, native_review_required, protected_crop,
    HORTICULTURE_GUIDANCE, PROTECTED_GUIDANCE, SPECIAL_CROP_GUIDANCE, special_crop, FOREST_GUIDANCE, forest_review,
    MULTIFUNCTION_GUIDANCE, DEHESA_GUIDANCE, multifunction_review, dehesa_review,
    nave_review, NAVE_GUIDANCE, energy_review, ENERGY_GUIDANCE, vessel_review, VESSEL_GUIDANCE, mining_review, MINING_GUIDANCE, RURAL_GUIDANCE, OPEN_URBAN_GUIDANCE, ARTIFICIAL_STATE_GUIDANCE,
    rural_review, open_urban_review, artificial_state_review, road_review, ROAD_GUIDANCE,
    channel_review, over_water_review, OVER_WATER_GUIDANCE, TEMPORARY_STREAM_GUIDANCE, WETLAND_COVERS, WETLAND_GUIDANCE, wetland_review, port_air_review, PORT_AIR_GUIDANCE, urban_review, urban_profile_review, URBAN_GUIDANCE, recreation_review, RECREATION_GUIDANCE, industry_review, INDUSTRY_GUIDANCE, utility_review, UTILITY_GUIDANCE, community_review, COMMUNITY_GUIDANCE)
from .siose_ar import herbaceous_review, HERBACEOUS_GUIDANCE, permanent_crop_review, PERMANENT_CROP_GUIDANCE, grass_review, GRASS_GUIDANCE
from .siose_wfs import (is_wfs_code, name as wfs_name, default_rule, needs_justification,
    profile_status, OFFSET, UNCONFIRMED_PREFIXES, AUTO_PREFIXES, CONTEXT_ONLY, WATER_GUIDANCE,
    has_user_evidence, decision_status, decision_note)


def _isolate_rule_note(box, field, coverage, *, forest=False):
    """Keep evidence specific to the selected profile when switching sensitive uses."""
    previous = box.currentData()
    drafts = {}

    def switch_note(_index):
        nonlocal previous
        current = box.currentData()
        drafts[previous] = field.text()
        if (forest or coverage in (102, 105, 145, 200, 210, 222, 223, 224, 231, 232, 241, 280, 290, 300, 301, 302, 320, 400, 412, 423, OFFSET+411, OFFSET+412, OFFSET+123, OFFSET+150, OFFSET+163, OFFSET+220, OFFSET+231, OFFSET+232, OFFSET+235, OFFSET+236, OFFSET+320, OFFSET+330) or coverage in WATER_GUIDANCE or coverage in ASSOCIATED_CROPS
                or any(k in ('21100-viveros', '21220', '32400-empantanadas') for k in (previous, current))):
            field.setText(drafts.get(current, ''))
        previous = current

    box.currentIndexChanged.connect(switch_note)


def _zero_profile_area(areas, selected):
    """Weighted land-cover area in the basin, excluding the external buffer."""
    total = 0.
    for key, name in selected.items():
        rule = RULES.get(name)
        if rule is not None and not any(rule.flat.values) and not any(rule.steep.values):
            total += areas.get(key, 0.)
    return total


def review(parent, inventory, reasons=None, *, approved=None, prior_reasons=None):
    _, _, areas, total = inventory
    dlg = QDialog(parent)
    dlg.setWindowTitle('P₀ · Revisar SIOSE AR y equivalencias SNCZI')
    dlg.resize(1250, 570)
    layout = QVBoxLayout(dlg)
    help_text = QLabel(f'Cobertura de la cuenca: {100*sum(areas.values())/total:.2f} %. '
        'Revise las propuestas antes de calcular. Cada elección se aplica a todas las superficies '
        'con la misma cobertura, atributos, usos y grupo de cultivo. Justifique los cambios fuera de propuesta, las zonas quemadas y los viveros de secano. Las mezclas se ponderan por porcentaje. '
        'Una hipótesis sin fuente permanece provisional. CLC2018 es solo una evidencia auxiliar, no una confirmación. '
        'El 0 % puede corresponder solo al buffer. Las zonas sin datos se excluyen. Equivalencias de trabajo, sin homologación oficial.')
    help_text.setWordWrap(True)
    layout.addWidget(help_text)
    burned = sum(area for k,area in areas.items() if 47 in k[1] or k[0] == OFFSET+353)
    if burned:
        fire = QLabel(f'Zonas quemadas · 47 (zq) · {burned/10000:.2f} ha. Confirme CLC 334 / 33400 '
                      'solo si la fecha y el estado de la cubierta lo justifican. A/B/C/D: 15/8/6/4 mm.')
        fire.setStyleSheet('color: #8c320b; background: #fff0dc; padding: 5px')
        fire.setWordWrap(True)
        layout.addWidget(fire)
    table = QTableWidget(len(areas), 6, dlg)
    table.setHorizontalHeaderLabels(['Cobertura SIOSE AR', 'Atributos', '% cuenca', 'Uso y laboreo SNCZI', 'P₀ (mm) · A / B / C / D', 'Fuente o justificación'])
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    layout.addWidget(table)
    boxes = {}
    notes = {}
    for i, key in enumerate(sorted(areas, key=areas.get, reverse=True)):
        cov, flags = key[:2]
        crop = crop_group(key)
        info = [f'{a} {ATTRS.get(a,"¿?")}' for a in flags]
        if len(key)>2 and key[2]:
            info.append('Uso '+','.join(map(str,key[2])))
        if crop is not None:
            info.append(f'DA {crop} · '+CROPS.get(crop,'sin identificar'))
        from .siose_wfs_auxiliary import context_info,recommend,declaration_guidance
        context=context_info(key) if is_wfs_code(cov) else None
        if context:
            info.append(context['detail'])
            guidance = declaration_guidance(context)
            if guidance:
                info.append(guidance)
        if cov in CONTEXT_ONLY:
            info.append(CONTEXT_ONLY[cov])
        if cov in WATER_GUIDANCE:
            info.append(WATER_GUIDANCE[cov])
        if cov in VEGETATION_GUIDANCE:
            info.append(VEGETATION_GUIDANCE[cov])
        woody = abandoned_woody_crop(key)
        association = woody_association(key)
        if woody or association or cov in WOODY_GUIDANCE:
            info.append(WOODY_GUIDANCE[woody or association or cov])
        if permanent_crop_review(key):
            info.append(PERMANENT_CROP_GUIDANCE)
        if herbaceous_review(key):
            info.append(HERBACEOUS_GUIDANCE)
        if grass_review(key) or cov == 290:
            info.append(GRASS_GUIDANCE)
        if unidentified_abandoned_crop(key):
            info.append(UNKNOWN_ABANDONMENT_GUIDANCE)
        if cov == 102:
            info.append(GREEN_GUIDANCE)
        if recreation_review(key):
            info.append(RECREATION_GUIDANCE)
        if industry_review(key):
            info.append(INDUSTRY_GUIDANCE)
        if utility_review(key):
            info.append(UTILITY_GUIDANCE)
        if community_review(key):
            info.append(COMMUNITY_GUIDANCE)
        if cov == 105:
            info.append(POOL_GUIDANCE)
        if cov == 423:
            info.append(SALT_GUIDANCE)
        if cov == 145:
            info.append(RAIL_GUIDANCE)
        if road_review(key):
            info.append(ROAD_GUIDANCE)
        if channel_review(key):
            info.append(OVER_WATER_GUIDANCE if over_water_review(key) else TEMPORARY_STREAM_GUIDANCE)
        if forest_review(key):
            info.append(FOREST_GUIDANCE)
        if multifunction_review(key):
            info.append(MULTIFUNCTION_GUIDANCE)
        if dehesa_review(key):
            info.append(DEHESA_GUIDANCE)
        if nave_review(key):
            info.append(NAVE_GUIDANCE)
        if urban_review(key) or cov in (101,104):
            info.append(URBAN_GUIDANCE)
        if port_air_review(key):
            info.append(PORT_AIR_GUIDANCE)
        if energy_review(key):
            info.append(ENERGY_GUIDANCE)
        if vessel_review(key):
            info.append(VESSEL_GUIDANCE)
        if cov in WETLAND_COVERS:
            info.append(WETLAND_GUIDANCE)
        if mining_review(key):
            info.append(MINING_GUIDANCE)
        if rural_review(key):
            info.append(RURAL_GUIDANCE)
        if open_urban_review(key):
            info.append(OPEN_URBAN_GUIDANCE)
        if artificial_state_review(key):
            info.append(ARTIFICIAL_STATE_GUIDANCE)
        warnings = conflicts(key)
        info.extend('⚠ '+msg for msg in warnings)
        for j, text in enumerate((wfs_name(cov) if is_wfs_code(cov) else f'{cov} · '+NAMES.get(str(cov),'Sin identificar'),
                ' · '.join(info) or '—', f'{100*areas[key]/total:.3f}')):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            table.setItem(i,j,item)
        keys = candidate_keys(key)
        wfs = is_wfs_code(cov)
        prior=(prior_reasons or {}).get(key,'')
        saved=(approved or {}).get(key)
        # Match automatic recalculation: an old auxiliary proposal is not
        # a user's choice. Preserve explicit hypotheses and documented edits.
        if (cov in CONTEXT_ONLY or cov in (OFFSET+114,OFFSET+162,OFFSET+210,OFFSET+412)) and (not prior.strip() or prior.startswith(AUTO_PREFIXES)):
            saved=None
        if not wfs and (native_review_required(key) or needs_justification(cov, saved)) and not has_user_evidence(prior):
            saved=None  # A previous choice is not proof of the specific functional site.
        default = saved or (recommend(cov,context)[0] if wfs else propose(key)[1])
        if wfs and needs_justification(cov) and not has_user_evidence((prior_reasons or {}).get(key,'')):
            default = None
        note = notes[key] = QLineEdit()
        note.setPlaceholderText('Fuente y fecha' if 47 in flags or cov==OFFSET+353 else 'Observaciones')
        note.setText('' if prior.startswith(UNCONFIRMED_PREFIXES) else prior)
        table.setCellWidget(i,5,note)
        box = boxes[key] = QComboBox()
        from .siose_wfs_validation import AUDIT, tooltip
        if wfs and cov-OFFSET in AUDIT:
            audit_tip=tooltip(cov-OFFSET)
            table.item(i,0).setToolTip(audit_tip)
            note.setToolTip(audit_tip)
        else:
            audit_tip=''
        box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        box.setMaxVisibleItems(16)
        box.addItem('⚠ Revisar datos' if warnings or needs_justification(cov) or native_review_required(key) else 'Seleccionar uso…', None)
        rank = {v:i for i,v in enumerate(keys)}
        for k,r in sorted(RULES.items(),key=lambda item: (rank.get(item[0],len(keys)),item[0])):
            box.addItem(('Propuesta · ' if k in rank else '')+r.label,k)
        preview = QLabel()
        def refresh(_index, combo=box, label=preview, field=note, proposed=keys, source=key, guidance=audit_tip):
            value = combo.currentData()
            required = bool(value and (source[0] in (105, 423) or value not in proposed or value == '33400' or 47 in source[1] or native_review_required(source) or needs_justification(source[0],value)))
            field.setProperty('required', required)
            field.setPlaceholderText(('Fuente y fecha del incendio' if value == '33400' or source[0]==OFFSET+353 or 47 in source[1] else 'Justificar elección')
                                     if required else ('Fuente de la decisión (opcional)' if is_wfs_code(source[0]) else 'Observaciones'))
            if source[0] == 105:
                field.setPlaceholderText('Fuente, fecha y estado del vaso')
                guidance = POOL_GUIDANCE
            if source[0] == 423:
                field.setPlaceholderText('Fuente, fecha y tipo de explotación')
                guidance = SALT_GUIDANCE
            if source[0] in VEGETATION_GUIDANCE:
                guidance = VEGETATION_GUIDANCE[source[0]]
            if required and (source[0] in VEGETATION_GUIDANCE or source[0] in (OFFSET+320, OFFSET+330)):
                field.setPlaceholderText('Formación, cobertura, fuente y fecha')
            woody = abandoned_woody_crop(source)
            if woody:
                guidance = WOODY_GUIDANCE[woody]
                if value != '33400' and 47 not in source[1]:
                    field.setPlaceholderText('Cubierta actual, fecha y fuente')
            if ((woody_association(source) and not woody and 47 not in source[1])
                    or (source[0] == OFFSET+236 and required)):
                field.setPlaceholderText('Composición, régimen, geometría, fecha y fuente')
                guidance = ASSOCIATION_GUIDANCE
            if unidentified_abandoned_crop(source) and 47 not in source[1]:
                field.setPlaceholderText('Cubierta actual, geometría, fecha y fuente')
                guidance = UNKNOWN_ABANDONMENT_GUIDANCE
            if permanent_crop_review(source) and not woody and 47 not in source[1]:
                guidance = PERMANENT_CROP_GUIDANCE
                field.setPlaceholderText('Cubierta, especie, régimen, geometría, fecha y fuente')
            if (grass_review(source) or source[0] in (290,OFFSET+240)) and 47 not in source[1]:
                guidance = GRASS_GUIDANCE if source[0] != OFFSET+240 else WATER_GUIDANCE[source[0]]
                if required:
                    field.setPlaceholderText('Permanencia, cubierta, siega/pastoreo, geometría, fecha y fuente')
            if source[0] in (OFFSET+232,223,224,200) and value == '31100':
                field.setPlaceholderText('Especie, estructura forestal, geometría, fecha y fuente')
            if (source[0] == 241 and not woody or special_crop(source)
                    or source[0] == OFFSET+235) and 47 not in source[1]:
                field.setPlaceholderText('Especie, estructura, suelo entre filas, riego, laboreo, fecha y fuente' if required else 'Fuente de la decisión (opcional)')
                guidance = SPECIAL_CROP_GUIDANCE
            if (forest_review(source) or source[0] in (OFFSET+311,OFFSET+312,OFFSET+313)) and 47 not in source[1]:
                guidance = FOREST_GUIDANCE if forest_review(source) else guidance
                if required:
                    field.setPlaceholderText('Especie, altura, FCC, sotobosque, fase, geometría, fecha y fuente')
            if multifunction_review(source) or dehesa_review(source):
                guidance = ' '.join(text for active,text in (
                    (multifunction_review(source),MULTIFUNCTION_GUIDANCE),
                    (dehesa_review(source),DEHESA_GUIDANCE)) if active)
                if required and value != '33400' and 47 not in source[1]:
                    field.setPlaceholderText('Cubierta, composición, manejo, geometría, fecha y fuente')
            if nave_review(source) or energy_review(source) or rural_review(source) or open_urban_review(source) or artificial_state_review(source):
                guidance = ' '.join(text for active,text in (
                    (nave_review(source),NAVE_GUIDANCE),
                    (energy_review(source),ENERGY_GUIDANCE),
                    (rural_review(source),RURAL_GUIDANCE),
                    (open_urban_review(source),OPEN_URBAN_GUIDANCE),
                    (artificial_state_review(source),ARTIFICIAL_STATE_GUIDANCE)) if active)
            if required and (nave_review(source) or energy_review(source) or rural_review(source) or open_urban_review(source) or artificial_state_review(source)
                             or source[0] in (OFFSET+121,OFFSET+122,OFFSET+171)):
                field.setPlaceholderText('Actividad, cubierta, drenaje, geometría, fecha y fuente')
            if source[0] == 102:
                guidance = GREEN_GUIDANCE
                if value == '14210':
                    field.setPlaceholderText('Fuente, fecha y campo de golf')
            if source[0] == 145:
                guidance = RAIL_GUIDANCE
                if value == '12220':
                    field.setPlaceholderText('Fuente, fecha y recinto ferroviario')
            if road_review(source) or source[0] == OFFSET+161:
                if road_review(source):
                    guidance = ROAD_GUIDANCE
                if required:
                    field.setPlaceholderText('Firme, tipo de vía, cubierta, geometría, fecha y fuente')
            if source[0] == OFFSET+163 and required:
                field.setPlaceholderText('Pista no sellada, actividad, fuente y fecha')
            if (source[0] == 280 or source[0] == OFFSET+150) and 47 not in source[1]:
                field.setPlaceholderText('Composición, sellado, laboreo, fecha y fuente' if required else 'Fuente de la decisión (opcional)')
                guidance = HORTICULTURE_GUIDANCE if source[0] == 280 else guidance
            if (protected_crop(source) or source[0] == OFFSET+220 or value == '21220') and 47 not in source[1]:
                field.setPlaceholderText('Material, fracción cubierta, drenaje, fecha y fuente')
                guidance = PROTECTED_GUIDANCE
            if value == '32400-empantanadas':
                field.setPlaceholderText('Fuente, fecha, vegetación e inundación')
                guidance = 'Justifique el carácter pantanoso y la estructura leñosa. CLC 324 por sí solo no basta.'
            if value == '21100-viveros':
                field.setPlaceholderText('Fuente y fecha del vivero de secano')
                guidance = ('SNCZI histórico · 0 mm en A–D. La 5.2-IC de 2018 usa otro perfil. '
                            'Verifique uso, secano, fecha y superficie antes de aplicar esta fila.')
            if channel_review(source):
                guidance = OVER_WATER_GUIDANCE if over_water_review(source) else TEMPORARY_STREAM_GUIDANCE
                field.setPlaceholderText('Cauce/suelo de ribera, superficie, permanencia, fecha y fuente')
            if vessel_review(source) or source[0] == OFFSET+172:
                if required:
                    field.setPlaceholderText('Tipo de vaso/residuo, actividad, estado, superficie, fecha y fuente')
                guidance = VESSEL_GUIDANCE if vessel_review(source) else guidance
            if urban_review(source) or urban_profile_review(source[0],value) or source[0] in (OFFSET+111,OFFSET+112,OFFSET+113):
                if not is_wfs_code(source[0]):
                    guidance = URBAN_GUIDANCE
                if required:
                    field.setPlaceholderText('Tejido, actividad, sellado, geometría, fecha y fuente')
            if community_review(source):
                guidance = COMMUNITY_GUIDANCE
                if required:
                    field.setPlaceholderText('Actividad, cubierta, estado, ubicación, geometría, fecha y fuente')
            if utility_review(source):
                guidance = UTILITY_GUIDANCE
                if required:
                    field.setPlaceholderText('Actividad, residuo/cubierta, estado, geometría, fecha y fuente')
            if industry_review(source) or source[0] == OFFSET+130:
                if industry_review(source):
                    guidance = INDUSTRY_GUIDANCE
                if required:
                    field.setPlaceholderText('Actividad, cubierta, estado, geometría, fecha y fuente')
            if recreation_review(source) or source[0] in (OFFSET+114,OFFSET+140):
                if recreation_review(source):
                    guidance = RECREATION_GUIDANCE
                if required:
                    field.setPlaceholderText('Actividad, cubierta, drenaje, geometría, fecha y fuente')
            if port_air_review(source) or source[0] in (OFFSET+162,OFFSET+163):
                if port_air_review(source):
                    guidance = PORT_AIR_GUIDANCE
                if required:
                    field.setPlaceholderText('Actividad, cubierta, estado, geometría, fecha y fuente')
            if source[0] in WETLAND_COVERS or source[0] in (OFFSET+411,OFFSET+412):
                if required:
                    field.setPlaceholderText('Tipo de humedal, cubierta, alteración, geometría, fecha y fuente')
                guidance = WETLAND_GUIDANCE if source[0] in WETLAND_COVERS else guidance
            if mining_review(source) or source[0] == OFFSET+123:
                if required:
                    field.setPlaceholderText('Actividad, material, cubierta actual, geometría, fecha y fuente')
                guidance = MINING_GUIDANCE if mining_review(source) else guidance
            field.setStyleSheet('background:#ffecd5;color:#452100' if required else '')
            combo.setToolTip(combo.currentText()+('\n\n'+guidance if guidance else ''))
            rule = RULES.get(combo.currentData())
            if not rule:
                label.setText('Pendiente')
                return
            values = lambda band: ' / '.join(map(str,band.values))
            label.setText(('<3 %   '+values(rule.flat)+'\n≥3 %   '+values(rule.steep))
                          if rule.needs_slope else values(rule.flat))
        box.currentIndexChanged.connect(refresh)
        refresh(0)
        table.setCellWidget(i,4,preview)
        if default:
            box.setCurrentIndex(box.findData(default))
        _isolate_rule_note(box, note, woody or association or cov,
                           forest=forest_review(key) or multifunction_review(key) or dehesa_review(key)
                           or nave_review(key) or energy_review(key) or vessel_review(key) or mining_review(key) or rural_review(key) or open_urban_review(key) or artificial_state_review(key)
                           or road_review(key) or channel_review(key) or port_air_review(key) or urban_review(key)
                           or recreation_review(key) or industry_review(key) or utility_review(key) or community_review(key) or cov in (101,104,OFFSET+111,OFFSET+112,OFFSET+113,OFFSET+114,OFFSET+140)
                           or cov in (OFFSET+121,OFFSET+122,OFFSET+130,OFFSET+161,OFFSET+171,OFFSET+172,OFFSET+210,OFFSET+311,OFFSET+312,OFFSET+313))
        table.setCellWidget(i,3,box)
    table.resizeColumnsToContents()
    table.setColumnWidth(0, 175)
    table.setColumnWidth(1, 225)
    table.setColumnWidth(3, 340)
    table.setColumnWidth(5, 200)
    table.setColumnWidth(4, 195)
    table.verticalHeader().setDefaultSectionSize(max(46, table.fontMetrics().height()*2+12))
    table.horizontalHeader().setStretchLastSection(True)
    table.resizeRowsToContents()
    for i in range(len(areas)):
        table.setRowHeight(i,max(48,table.rowHeight(i)))
    zero_area = QLabel(dlg)
    zero_area.setObjectName('HidroCAUMAXSioseZeroArea')
    zero_area.setWordWrap(True)
    zero_area.setStyleSheet('background:#e5f3fa; color:#154765; padding:4px')
    layout.addWidget(zero_area)
    def show_zero_area():
        selected = {k: box.currentData() for k, box in boxes.items()}
        zero = _zero_profile_area(areas, selected)
        zero_area.setVisible(zero > 0)
        if zero > 0:
            fraction = f'{zero/10000:.3f} ha · {100*zero/total:.2f} %'.replace('.', ',')
            zero_area.setText(f'P₀ = 0 mm en los cuatro grupos · {fraction} de la cuenca. '
                              'Se pondera solo la fracción de cubierta asignada. Se excluye la franja exterior.')
    for box in boxes.values():
        box.currentIndexChanged.connect(show_zero_area)
    show_zero_area()
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText('Calcular P₀')
    buttons.rejected.connect(dlg.reject)
    def accept():
        if any(not b.currentData() for b in boxes.values()):
            QMessageBox.warning(dlg,'P₀','Faltan correspondencias. Revise las filas pendientes.')
        else:
            for i,(key,field) in enumerate(notes.items()):
                if field.property('required') and not has_user_evidence(field.text()):
                    table.scrollToItem(table.item(i,0))
                    field.setFocus()
                    if (protected_crop(key) or key[0] == OFFSET+220 or boxes[key].currentData() == '21220') and 47 not in key[1]:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique material, fracción cubierta, captación, drenaje, fecha y fuente.')
                        return
                    if channel_review(key):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique cauce o suelo de ribera, superficie, permanencia, fecha y fuente.')
                        return
                    if abandoned_woody_crop(key) and 47 not in key[1]:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique la cubierta actual, la fecha y la fuente del cultivo abandonado.')
                        return
                    if forest_review(key) and 47 not in key[1]:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique cubierta forestal, fase de turno, geometría, fecha y fuente.')
                        return
                    if road_review(key) or key[0] == OFFSET+161:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique tipo de vía, firme, cubierta, geometría, fecha y fuente.')
                        return
                    if community_review(key):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {COMMUNITY_GUIDANCE}')
                        return
                    if utility_review(key):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {UTILITY_GUIDANCE}')
                        return
                    if industry_review(key) or key[0] == OFFSET+130:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {INDUSTRY_GUIDANCE}')
                        return
                    if recreation_review(key) or key[0] in (OFFSET+114,OFFSET+140):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {RECREATION_GUIDANCE}')
                        return
                    if urban_review(key) or urban_profile_review(key[0],boxes[key].currentData()) or key[0] in (OFFSET+111,OFFSET+112,OFFSET+113):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {URBAN_GUIDANCE}')
                        return
                    if energy_review(key) or key[0] == OFFSET+171:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {ENERGY_GUIDANCE}')
                        return
                    if port_air_review(key) or key[0] in (OFFSET+162,OFFSET+163):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {PORT_AIR_GUIDANCE}')
                        return
                    if wetland_review(key) or key[0] in (OFFSET+411,OFFSET+412):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {WETLAND_GUIDANCE}')
                        return
                    if mining_review(key) or key[0] == OFFSET+123:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {MINING_GUIDANCE}')
                        return
                    if vessel_review(key) or key[0] == OFFSET+172:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {VESSEL_GUIDANCE}')
                        return
                    if nave_review(key):
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. {NAVE_GUIDANCE}')
                        return
                    if native_review_required(key) and 47 not in key[1] and boxes[key].currentData() != '21100-viveros':
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique composición o cubierta actual, régimen, geometría, fecha y fuente.')
                        return
                    if key[0] == 423:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique la explotación salinera y la fecha.')
                        return
                    if key[0] == 105:
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique el estado de la piscina y la fecha.')
                        return
                    if boxes[key].currentData() == '32400-empantanadas':
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique vegetación, inundación y fecha.')
                        return
                    if boxes[key].currentData() == '21100-viveros':
                        QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Justifique el vivero de secano. '
                                            'El SNCZI histórico asigna 0 mm en los cuatro grupos.')
                        return
                    QMessageBox.warning(dlg,'P₀',f'Fila {i+1}. Indique la fuente o el motivo de la elección. '
                                        'Para incendios indique la fecha y la fuente del perímetro.')
                    return
            dlg.accept()
    buttons.accepted.connect(accept)
    layout.addWidget(buttons)
    if dlg.exec_() == QDialog.Accepted:
        if reasons is not None:
            for k,field in notes.items():
                note=field.text().strip()
                if is_wfs_code(k[0]):
                    value=boxes[k].currentData()
                    previous=(prior_reasons or {}).get(k,'')
                    old=(approved or {}).get(k)
                    suggested,suggestion_note=recommend(k[0],context_info(k))
                    if not note and old==value and previous.startswith('Auxiliar WFS') and k[0] not in CONTEXT_ONLY and k[0] != OFFSET+114:
                        note=previous
                    elif not note and context_info(k) and value==suggested:
                        note=suggestion_note
                    else:
                        note=decision_note(k[0],value,note,manual=True)
                reasons[k]=note
        return {k:b.currentData() for k,b in boxes.items()}


def _run(parent, title, function, *, tracker=None):
    progress = QProgressDialog(title, 'Cancelar', 0, 0, parent)
    progress.setWindowTitle('SIOSE AR')
    progress.setWindowModality(Qt.WindowModal)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    outcome = []
    def finished(error, result=None):
        outcome.append((error,result))
        progress.accept()
    task = QgsTask.fromFunction(title, function, on_finished=finished)
    if not QgsApplication.taskManager().addTask(task):
        raise RuntimeError('No se pudo iniciar el cálculo.')
    if tracker is not None:
        timer = QTimer(progress)
        timer.timeout.connect(lambda: progress.setLabelText(tracker.display()[0]))
        timer.start(1000)
    progress.exec_()
    if tracker is not None:
        timer.stop()
    if not outcome:
        task.cancel()
        return None
    error, result = outcome[0]
    if error:
        raise error
    return result


def source_digest(path, cancelled=lambda:False):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while True:
            if cancelled(): raise InterruptedError('Lectura SIOSE cancelada.')
            block=stream.read(1024*1024)
            if not block: break
            h.update(block)
    return h.hexdigest()


def same_source(record,path,cancelled=lambda:False):
    if not record: return False
    if record.get('source_sha256'):
        return source_digest(path,cancelled)==record['source_sha256']
    # Previous releases had no digest; accept only the unmodified same file.
    try:
        p=Path(path);stat=p.stat()
        return Path(record['source']).resolve()==p.resolve() and record.get('source_identity')==[stat.st_size,stat.st_mtime_ns]
    except (OSError,ValueError,TypeError,KeyError):
        return False


def write_approved_po(analysis, dem, soil, path, inside, ring, selected, reasons,
                      target, metres, cancelled, *, vector_edited=False, soil_choice=None):
    """Generate a fresh native-MDT P₀ and preserve the approved SNCZI decisions."""
    log = target.with_suffix('.siose.json')
    clip = target.with_suffix('.recorte.tif')
    if log.exists() or clip.exists():
        raise ValueError('Elija otro nombre para conservar las equivalencias existentes.')
    areas = dict(inside[2])
    if ring:
        for key in ring[2]:
            areas.setdefault(key, 0.)
    inventory = (inside[0], inside[1], areas, inside[3])
    if set(selected) != set(areas) or any(v not in RULES for v in selected.values()):
        raise ValueError('Hay coberturas SIOSE AR sin una equivalencia supervisada.')
    reasons=dict(reasons)
    for key,value in selected.items():
        note=reasons.get(key,'')
        if channel_review(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación de cauce o suelo de ribera, superficie, permanencia, fecha y fuente.')
        if (protected_crop(key) or key[0] == OFFSET+220 or value == '21220') and not has_user_evidence(note):
            raise ValueError('Falta la justificación de material, fracción cubierta y drenaje en Ajustar uso; 21220 histórico asigna 0 mm.')
        if abandoned_woody_crop(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación de la cubierta actual del cultivo leñoso abandonado en Ajustar uso.')
        if forest_review(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación de la cubierta actual forestal, fase de turno, geometría y fecha en Ajustar uso.')
        if (urban_review(key) or urban_profile_review(key[0],value) or
                (key[0] in (OFFSET+111,OFFSET+112,OFFSET+113) and needs_justification(key[0],value))) and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + URBAN_GUIDANCE)
        if port_air_review(key) and not has_user_evidence(note):
            raise ValueError(PORT_AIR_GUIDANCE)
        if (industry_review(key) or (key[0] == OFFSET+130 and needs_justification(key[0],value))) and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + INDUSTRY_GUIDANCE)
        if (recreation_review(key) or
                (key[0] in (OFFSET+114,OFFSET+140) and needs_justification(key[0],value))) and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + RECREATION_GUIDANCE)
        if wetland_review(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación del humedal/turbera. ' + WETLAND_GUIDANCE)
        if mining_review(key) and not has_user_evidence(note):
            raise ValueError(MINING_GUIDANCE)
        if vessel_review(key) and not has_user_evidence(note):
            raise ValueError(VESSEL_GUIDANCE)
        if community_review(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + COMMUNITY_GUIDANCE)
        if utility_review(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + UTILITY_GUIDANCE)
        if (rural_review(key) or open_urban_review(key) or artificial_state_review(key)) and not has_user_evidence(note):
            raise ValueError('Falta la justificación de actividad, cubierta, drenaje, geometría y fecha de la instalación o suelo urbano.')
        if road_review(key) and not has_user_evidence(note):
            raise ValueError('Falta la justificación de firme, tipo de vía, cubierta, geometría, fecha y fuente.')
        if energy_review(key) and not has_user_evidence(note):
            raise ValueError(ENERGY_GUIDANCE)
        if nave_review(key) and not has_user_evidence(note):
            raise ValueError(NAVE_GUIDANCE)
        if permanent_crop_review(key) and value != '21100-viveros' and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + PERMANENT_CROP_GUIDANCE)
        if grass_review(key) and value != '21100-viveros' and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + GRASS_GUIDANCE)
        if herbaceous_review(key) and value != '21100-viveros' and not has_user_evidence(note):
            raise ValueError('Falta la justificación. ' + HERBACEOUS_GUIDANCE)
        if native_review_required(key) and value != '21100-viveros' and not has_user_evidence(note):
            raise ValueError('Falta la justificación de la composición o cubierta actual del cultivo en Ajustar uso.')
        if key[0] == 423 and not has_user_evidence(note):
            raise ValueError('Justifique la explotación salinera en Ajustar uso.')
        if key[0] == 105 and not has_user_evidence(note):
            raise ValueError('Justifique el estado de la piscina en Ajustar uso.')
        if value == '21100-viveros' and not has_user_evidence(note):
            raise ValueError('Falta la justificación del vivero de secano en Ajustar uso antes de aplicar 0 mm.')
        if (value not in candidate_keys(key) or value=='33400' or 47 in key[1] or needs_justification(key[0],value)) and not has_user_evidence(note):
            raise ValueError('Falta la justificación de una equivalencia SIOSE AR.')
        if is_wfs_code(key[0]):
            reasons[key]=decision_note(key[0],value,note,manual=False)
        else:
            reasons[key]=note
    from .po_clip import clip_po_to_basin
    cover=make_cover(inside,{k:selected[k] for k in inside[2]},analysis.crs_wkt)
    if ring:
        extra=make_cover(ring,{k:selected[k] for k in ring[2]},analysis.crs_wkt)
        for feature in extra.features:
            feature.po_code='buffer_'+feature.po_code
        cover.buffered_features=extra.features
    soil_choice = normalise_choice(soil_choice)
    sources = soil if isinstance(soil,dict) else {'hysogs':soil,'igme':None}
    result = calculate_soil(analysis,dem,sources,cover,target,soil_choice,
                            buffer_metres=metres,cancelled=cancelled)
    clip_po_to_basin(str(target),analysis.geometry_wkb,analysis.crs_wkt,clip,
                     kind='po_internal',buffer_metres=metres,buffer_all_touched=True,cancelled=cancelled)
    for section in (result, result['stats']):
        section['notes'] = [note.replace('CLC2000 por centro de celda','SIOSE AR por superficie')
                            .replace('CLC2000','SIOSE AR') for note in section['notes']]
    source_stat=Path(path).stat()
    record = dict(source=str(path), source_identity=[source_stat.st_size,source_stat.st_mtime_ns],
        source_sha256=source_digest(path,cancelled) if any(is_wfs_code(k[0]) for k in selected) else None,
        dem=str(dem), soil=str(sources.get('hysogs') or ''), result=result,
        soil_method=result['soil_method'], soil_comparison=result['soil_comparison'],
        nomenclature='CODIIGE · WFS SIOSE AR 2017' if any(is_wfs_code(k[0]) for k in selected) else 'SIOSE AR nativo',
        vector_edited=bool(vector_edited),
        zero_profile_area_m2=_zero_profile_area(inside[2], selected),
        method='SIOSE AR · ponderación de P₀ por fracción de cobertura · SNCZI Anejo II Tabla 2',
        rules=[dict(coverage=k[0], cod_iige=k[0]-10000 if is_wfs_code(k[0]) else None, attributes=k[1], uses=k[2] if len(k)>2 else (),
                   crop_group=crop_group(k), wfs_context=k[4] if len(k)>4 else None, conflicts=conflicts(k), candidates=propose(k)[0],
                   proposed_rules=candidate_keys(k), justification=reasons[k],
                   status=decision_status(k[0],v,reasons[k]) if is_wfs_code(k[0]) else 'supervisada',
                   outside_proposal=v not in candidate_keys(k), rule=v, clc=RULES[v].code,
                   description=RULES[v].label,
                   flat_abcd=RULES[v].flat.values, steep_abcd=RULES[v].steep.values, area_m2=inventory[2][k])
               for k,v in selected.items()])
    with log.open('x',encoding='utf-8') as stream:
        json.dump(record,stream,ensure_ascii=False,indent=2)
    return result


def read_approved_rules(log):
    """Reuse only explicitly approved signatures from the existing log."""
    with Path(log).open(encoding='utf-8') as stream:
        record = json.load(stream)
    selected, reasons = {}, {}
    for item in record['rules']:
        key = (int(item['coverage']), tuple(item['attributes']))
        if item.get('wfs_context') is not None:
            if not is_wfs_code(key[0]) or not isinstance(item['wfs_context'],str):
                raise ValueError('Contexto auxiliar WFS no válido.')
            key+=(tuple(item.get('uses', ())),None,item['wfs_context'])
        else:
            if item.get('uses') or item.get('crop_group') is not None:
                key += (tuple(item.get('uses', ())),)
            if item.get('crop_group') is not None:
                key += (int(item['crop_group']),)
        value = item['rule']
        reason = item.get('justification', '')
        if value not in RULES or key in selected and selected[key] != value:
            raise ValueError('Equivalencia SIOSE AR guardada no válida o contradictoria.')
        historical = (is_wfs_code(key[0]) and value in item.get('proposed_rules', ())
                      and not needs_justification(key[0]) and value != '33400')
        # Keep old pool decisions readable, but require evidence before
        # recalculation, including for previously proposed parcel profiles.
        if key[0] in (105,106) and value in ('14220','11220','14210','14200','14100'):
            historical = value in item.get('proposed_rules', ())
        if key[0] == 241 and RULES[value].code in ('22200','24100'):
            historical = value in item.get('proposed_rules', ())
        if (protected_crop(key) or herbaceous_review(key) or grass_review(key) or permanent_crop_review(key) or special_crop(key) or forest_review(key) or multifunction_review(key)
                or dehesa_review(key) or nave_review(key) or energy_review(key) or vessel_review(key) or mining_review(key) or rural_review(key) or open_urban_review(key) or artificial_state_review(key) or road_review(key) or channel_review(key)
                or wetland_review(key) or port_air_review(key) or urban_review(key) or urban_profile_review(key[0],value) or recreation_review(key) or industry_review(key) or utility_review(key) or community_review(key) or key[0] == 280) and value in item.get('proposed_rules', ()):
            # An old approved profile can be viewed but does not bypass the
            # new evidence gate before any recalculation.
            historical = True
        if key[0] == 290 and value in ('23100-arbolados','24330'):
            historical = value in item.get('proposed_rules', ())
        if native_review_required(key) and value in ('21100-abandonadas','23100-abandonados'):
            historical = value in item.get('proposed_rules', ())
        if (value not in candidate_keys(key) or value == '33400' or 47 in key[1] or needs_justification(key[0])) and (
                not has_user_evidence(reason)) and not historical:
            raise ValueError('Falta la justificación de una equivalencia SIOSE AR guardada.')
        selected[key], reasons[key] = value, reason
    return record, selected, reasons


def calculate(controller):
    parent = controller.dialog
    analysis = parent.analysis
    try:
        if analysis is None or parent._resolution_pending or not parent._surface_valid:
            raise ValueError('Espere a que finalice el cálculo de la cuenca.')
        dem = Path(str(parent.query.dem_path).split('|',1)[0])
        choice=controller.widget.po_soil_choice()
        soil=soil_inputs(parent,controller.project,choice)
        if not dem.is_file() or (choice['active']=='hysogs' and
                (not soil.get('hysogs') or not Path(soil['hysogs']).is_file())):
            raise ValueError('Se necesitan el MDT activo y los grupos hidrológicos seleccionados.')
        ui=controller.widget.siose_controls
        path,inside=ui.path,ui.inventory
        metres=ui.distance.value() if ui.buffer.isChecked() and ui.ring[0] else 0
        ring=ui.ring if metres else None
        areas=dict(inside[2])
        if ring:
            for k in ring[2]:
                areas.setdefault(k,0.)
        inventory=(inside[0],inside[1],areas,inside[3])
        reasons = {}
        approved, prior_reasons = {}, {}
        if ui.approved_log:
            try:
                previous, choices, justifications = read_approved_rules(ui.approved_log)
                if same_source(previous,path):
                    approved, prior_reasons = choices, justifications
            except (ValueError, KeyError, OSError, TypeError):
                pass
        selected = review(parent,inventory,reasons,approved=approved,prior_reasons=prior_reasons)
        if not selected:
            return
        from .storage_layout import results_directory
        from uuid import uuid4
        target = results_directory('PoRecortes',create=True)/f'Po_SIOSE_AR_{uuid4().hex}.tif'
        if not target.suffix:
            target = target.with_suffix('.tif')
        log = target.with_suffix('.siose.json')
        clip=target.with_suffix('.recorte.tif')
        if log.exists() or clip.exists():
            raise ValueError('Elija otro nombre para conservar las equivalencias existentes.')
        def work(task):
            return write_approved_po(analysis, dem, soil, path, inside, ring, selected, reasons,
                                     target, metres, task.isCanceled, vector_edited=ui.vector_edited, soil_choice=choice)
        result = _run(parent,'Calculando el ráster P₀ SIOSE AR…',work)
        if result is None or parent.analysis is not analysis or controller.widget.po_soil_choice()!=choice:
            return
        stats=result['stats']
        ui.accept_result(result,metres,clip,log)
        if stats['mean_mm'] is not None:
            ui.status.setText(f"P₀ calculado · cobertura válida {stats['valid_fraction']:.2%} de la cuenca. "+ui.status.text())
    except Exception as error:
        QMessageBox.warning(parent,'P₀ · SIOSE AR',str(error))
