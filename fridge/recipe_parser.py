"""레시피 API의 재료 글자를 재료 하나씩 나누고, 재료 이름을 같은 표기로 맞추는 함수들"""
import re

# 이름 앞에 붙는 손질 방법이나 소제목: '다진 마늘' -> '마늘'
PREFIX = re.compile(
    r'^(?:(?:다진|삶은|데친|볶은|불린|채 ?썬|송송 썬|썬|간|말린|마른|구운|으깬|깐|손질한|익힌|국물용'
    r'|양념|소스|고명|육수|주재료|부재료|재료|곁들임|드레싱)\s+|다진|저염|채썬|국물용|말린)'
)
# shortcut: 자주 나오는 동의어만 처리, 추천에서 빠지는 재료가 보이면 여기에 추가
SYNONYMS = {
    '계란': '달걀', '쇠고기': '소고기', '후추': '후춧가루', '후추가루': '후춧가루',
    '올리브오일': '올리브유', '브로컬리': '브로콜리', '통깨': '참깨', '깨': '참깨',
    '양송이': '양송이버섯', '케찹': '케첩', '토마토케첩': '케첩', '붉은고추': '홍고추',
    '토마토케찹': '케첩', '계핏가루': '계피가루', '계란흰자': '달걀흰자', '계란노른자': '달걀노른자',
}
AMOUNT_START = re.compile(r'[\d½⅓⅔¼¾⅛(]|약간|적당량|적정량|적량|소량')


def normalize(name):
    name = re.sub(r'\s+', ' ', name).strip(' .·-')
    while (shorter := PREFIX.sub('', name)) and shorter != name:
        name = shorter
    name = name.replace(' ', '')
    name = name.removesuffix('다진것') or name
    return SYNONYMS.get(name, name)


def parse_ingredients(text):
    """'양파 20g, 다진 마늘(5g)' -> {'양파': '20g', '마늘': '(5g)'}"""
    text = re.sub(r'<[^>]+>', '\n', text)  # <br> 태그
    text = re.sub(r'\[[^\]]*\]|[●•·*■▶]|(?:^|\s)-\s', '\n', text)  # [2인분], 글머리 기호
    text = re.sub(r'^\s*\([^)\d]*\)', '', text, flags=re.M)  # 줄 앞의 (반죽재료)
    result = {}
    for line in text.split('\n'):
        parts = re.split(r',(?![^()]*\))', line)  # 괄호 밖의 쉼표로만 나눔
        for part in parts:
            part = re.split(r'[:：>]', part)[-1].strip()  # '양념장 : 간장 5g'의 소제목 제거
            amount = AMOUNT_START.search(part)
            if not amount and len(parts) == 1:
                continue  # 양도 쉼표도 없는 줄은 소제목
            start = amount.start() if amount else len(part)
            name = normalize(part[:start])
            if name and len(name) <= 50:
                result.setdefault(name, part[start:].strip()[:200])
    return result


# 식약처 레시피는 나라 구분이 없어 요리 이름으로 짐작한다. 위에서부터 먼저 맞는 것을 쓴다.
# 토마토·샐러드·롤·연어·덮밥·카레처럼 한식에도 흔한 말은 넣지 않았다
# shortcut: 이름 키워드로 짐작하므로 틀리는 레시피가 있다, 틀린 것이 보이면 여기에 말을 더하거나 뺀다
CUISINE_KEYWORDS = [
    ("일식", re.compile("초밥|스시|우동|소바|돈가스|돈까스|가라아게|낫토|미소|샤브샤브|타다키|라멘|오니기리")),
    ("양식", re.compile(
        "파스타|스파게티|리조또|리소토|뇨끼|뇨키|라비올리|라자냐|피자|스테이크|그라탕|샌드위치|버거|카나페"
        "|프리타타|라따뚜이|스튜|수프|스프|크로켓|베이글|파니니|퐁듀|빠에야|카프레제|또띠아|타코"
        "|케이크|타르트|머핀|쿠키|팬케이크|무스|푸딩"
    )),
]


def guess_cuisine(title):
    """'토마토스프파스타' -> '양식', '와사비 연어초밥' -> '일식', 나머지는 '한식'"""
    for cuisine, pattern in CUISINE_KEYWORDS:
        if pattern.search(title):
            return cuisine
    return "한식"
