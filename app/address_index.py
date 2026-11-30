"""避難卡門牌索引使用的來源與文字正規化。"""

import re
import unicodedata

ADDRESS_SOURCE = {
    'title': '臺北市門牌位置數值資料',
    'agency': '臺北市政府民政局',
    'license': '政府資料開放授權條款-第1版',
    'page': 'https://data.gov.tw/dataset/155472',
}
BASE_NUMBER = r'[0-9]+(?:之[0-9]+)?'
SECTION_DIGITS = str.maketrans('123456789', '一二三四五六七八九')


def normalize_place_text(value: str) -> str:
    return ''.join(unicodedata.normalize('NFKC', value).replace('台', '臺').split())


def normalize_street(value: str) -> str:
    return re.sub(r'(?<![0-9])[1-9](?=段)', lambda m: m[0].translate(SECTION_DIGITS), value)
