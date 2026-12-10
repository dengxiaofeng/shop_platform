from app.services.fen95_base_data import (
    brand_aliases,
    match_fen95_brand_ids,
    match_ids_in_directory,
)


def test_brand_aliases_split_both_styles():
    assert brand_aliases("CELINE|思琳") == {"celine", "思琳"}
    assert brand_aliases("Balenciaga/巴黎世家") == {"balenciaga", "巴黎世家"}
    assert brand_aliases("Chloé/克洛伊") == {"chloe", "克洛伊"}
    assert brand_aliases("LOUIS VUITTON/路易威登（LV）") == {"louisvuitton", "路易威登", "lv"}


def test_match_fen95_brand_ids_by_aliases():
    remote = [(2, "Nike/耐克"), (551, "Nike"), (33, "Prada/普拉达"), (19016, "Coach/蔻驰")]
    assert match_fen95_brand_ids("Nike", remote) == [2, 551]
    assert match_fen95_brand_ids("耐克", remote) == [2]
    assert match_fen95_brand_ids("COACH|蔻驰", remote) == [19016]
    assert match_fen95_brand_ids("Celine", remote) == []


def test_match_ignores_accents_and_punctuation():
    remote = [(8976, "Chloé/克洛伊"), (61, "361°/361度")]
    assert match_fen95_brand_ids("Chloe", remote) == [8976]
    assert match_fen95_brand_ids("361°", remote) == [61]


def test_match_ids_in_directory():
    directory = {"nike": [2, 551], "耐克": [2], "prada": [33]}
    assert match_ids_in_directory("Nike", directory) == [2, 551]
    assert match_ids_in_directory("耐克", directory) == [2]
    assert match_ids_in_directory("PRADA", directory) == [33]
    assert match_ids_in_directory("Unknown", directory) == []


def test_synonyms_expand_abbreviations_and_old_translations():
    assert match_fen95_brand_ids("BV", [(7358, "Bottega Veneta/葆蝶家")]) == [7358]
    assert match_fen95_brand_ids("Calvin Klein", [(125, "CK")]) == [125]
    assert match_fen95_brand_ids("YSL", [(844, "Yves Saint Laurent/圣罗兰")]) == [844]
    assert match_fen95_brand_ids("Saint Laurent", [(844, "Yves Saint Laurent/圣罗兰")]) == [844]
    assert match_fen95_brand_ids("路易威顿", [(980, "LOUIS VUITTON/路易威登（LV）")]) == [980]
    assert match_fen95_brand_ids("古琦", [(17, "Gucci/古驰")]) == [17]
    assert match_fen95_brand_ids("Tiffany", [(33077, "TIFFANY & CO./蒂芙尼")]) == [33077]
    assert match_fen95_brand_ids("VCA", [(33085, "Van Cleef & Arpels/梵克雅宝")]) == [33085]
