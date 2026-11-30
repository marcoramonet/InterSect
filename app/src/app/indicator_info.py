INDICATOR_INFO: dict[str, dict[str, str]] = {
    "IBM": {"industry": "Tecnología", "description": "Servicios de nube híbrida, inteligencia artificial y consultoría empresarial."},
    "JPM": {"industry": "Servicios financieros", "description": "Mayor banco de EE. UU.: banca de inversión, comercial y gestión de activos."},
    "JNJ": {"industry": "Salud", "description": "Farmacéutica y dispositivos médicos; negocio defensivo y diversificado."},
    "HD": {"industry": "Consumo discrecional", "description": "Mayor minorista de mejoramiento del hogar y construcción en EE. UU."},
    "KO": {"industry": "Consumo básico", "description": "Bebidas no alcohólicas con distribución global; empresa defensiva y estable."},
    "XOM": {"industry": "Energía", "description": "Petrolera integrada: exploración, refinación y petroquímica."},
    "CAT": {"industry": "Industriales", "description": "Maquinaria de construcción y minería; sensible al ciclo económico."},
    "DIS": {"industry": "Comunicaciones y entretenimiento", "description": "Medios, parques temáticos y streaming (Disney+)."},
    "LIN": {"industry": "Materiales", "description": "Mayor proveedor mundial de gases industriales y de proceso."},
    "PLD": {"industry": "Bienes raíces", "description": "REIT líder en almacenes y centros logísticos."},
    "NEE": {"industry": "Servicios públicos", "description": "Utilidad eléctrica con gran presencia en energía eólica y solar."},
}


# Returns industry/description for a symbol, with a neutral fallback; used by the sidebar callback.
def info_for(symbol: str) -> dict[str, str]:
    return INDICATOR_INFO.get(symbol, {"industry": "N/D", "description": "Sin descripción disponible."})
