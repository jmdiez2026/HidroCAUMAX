"""SIOSE P0 coverage diagnostics and explicit use of a partial scalar mean."""
import hashlib
import json
import math

MIN_VALID_FRACTION = .99  # Same operational coverage criterion as WFS, not an official norm.
# Band 2 of the SIOSE class index. 0 = valid/outside (transparent).
CAUSES = {
    1: ('Sin grupo hidrológico válido', '#b536a0'),
    2: ('Sin pendiente válida', '#ee8d27'),
    3: ('Uso del suelo incompleto o conflicto SIOSE', '#c83a38'),
    4: ('Solape incompatible de usos', '#7433b9'),
    5: ('Sin equivalencia P₀ u otra entrada válida', '#6a737d'),
}


def is_siose_info(info):
    return isinstance(info,dict) and {'log','clip','resolution'} <= set(info)


def _number(value):
    return float(value) if (isinstance(value,(int,float)) and not isinstance(value,bool)
                            and math.isfinite(value)) else None


def _summary(row):
    return [_number(row.get('mean_mm')), _number(row.get('valid_fraction'))]


def _inputs(choice,info,stats):
    from .po_soil import normalise_choice, METHODS
    choice=normalise_choice(choice or None)
    if not stats or stats.get('status') not in ('ok','partial'):
        return choice, []
    active=choice['active']
    rows=[(active,_summary(stats))]
    if choice.get('aggregate'):
        comparison=info.get('soil_comparison',{})
        rows.extend((m,_summary(comparison.get(m,{}))) for m in METHODS if m!=active)
    return choice, rows


def issue(choice,info,stats):
    """List active/aggregate coverage below threshold or unverified."""
    _,rows=_inputs(choice,info,stats)
    if not rows:
        return ''
    from .po_soil import NAMES
    messages=[]
    for method,(_,fraction) in rows:
        if fraction is None or not 0 <= fraction <= 1+1e-8:
            messages.append(NAMES[method]+': cobertura no verificable')
        elif fraction<MIN_VALID_FRACTION:
            messages.append(NAMES[method]+': '+f'{fraction*100:.2f}'.replace('.',',')+' % válido')
    return ' · '.join(messages)


def signature(choice,info,stats):
    """Approval is for this specific set of means, coverage, edit and method.

    No filesystem path is used, so a verified portable project can be loaded
    at another location. A new calculation drops approval in accept_result().
    """
    choice,rows=_inputs(choice,info,stats)
    if (not rows or not issue(choice,info,stats)
            or any(v is None or v<0 or f is None or not 0<f<=1+1e-8 for _,(v,f) in rows)):
        return None
    data=(choice,rows,info.get('soil_method'),stats.get('status'),
          _number(stats.get('basin_area_m2')),stats.get('edited_clip_sha256'))
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def approved(choice,info,stats):
    token=signature(choice,info,stats)
    return token is not None and info.get('partial_approval')==token


def permitted(choice,info,stats):
    return not issue(choice,info,stats) or approved(choice,info,stats)
