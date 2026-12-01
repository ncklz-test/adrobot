"""Country codes for the geo field of the campaign form (spec 001 rule 7)."""

import re

# ISO 3166-1 alpha-2: the 249 officially assigned codes.
# The table is kept as text: a 249-item list literal would be 249 lines after formatting.
COUNTRY_CODES = frozenset(
    """
    AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ
    BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
    CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ
    DE DJ DK DM DO DZ
    EC EE EG EH ER ES ET
    FI FJ FK FM FO FR
    GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY
    HK HM HN HR HT HU
    ID IE IL IM IN IO IQ IR IS IT
    JE JM JO JP
    KE KG KH KI KM KN KP KR KW KY KZ
    LA LB LC LI LK LR LS LT LU LV LY
    MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ
    NA NC NE NF NG NI NL NO NP NR NU NZ
    OM
    PA PE PF PG PH PK PL PM PN PR PS PT PW PY
    QA
    RE RO RS RU RW
    SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ
    TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ
    UA UG UM US UY UZ
    VA VC VE VG VI VN VU
    WF WS
    YE YT
    ZA ZM ZW
    """.split()  # noqa: SIM905
)

_SEPARATORS = re.compile(r"[\s,]+")


def parse_geo(text: str) -> list[str]:
    """Split a comma- or space-separated list into unique upper-case codes, in input order.

    Raises ``ValueError`` naming every unknown code, or when no code is given.
    """
    codes = list(dict.fromkeys(part.upper() for part in _SEPARATORS.split(text) if part))
    if not codes:
        raise ValueError("Enter at least one country code, for example AU")
    unknown = [code for code in codes if code not in COUNTRY_CODES]
    if unknown:
        noun = "code" if len(unknown) == 1 else "codes"
        raise ValueError(f"Unknown country {noun}: {', '.join(unknown)}")
    return codes
