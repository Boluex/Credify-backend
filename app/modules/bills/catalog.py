from decimal import Decimal
from typing import TypedDict


class BillProduct(TypedDict):
    code: str
    name: str
    price: Decimal | None
    subtitle: str


class BillProvider(TypedDict):
    code: str
    name: str
    category: str
    products: list[BillProduct]


ELECTRICITY_PROVIDERS: list[BillProvider] = [
    {
        "code": code,
        "name": name,
        "category": "electricity",
        "products": [
            {
                "code": "prepaid",
                "name": "Prepaid Meter",
                "price": None,
                "subtitle": "Instant 20-digit STS token",
            },
            {
                "code": "postpaid",
                "name": "Postpaid Bill",
                "price": None,
                "subtitle": "Direct utility bill settlement",
            },
        ],
    }
    for code, name in [
        ("ikedc", "Ikeja Electric (IKEDC)"),
        ("ekedc", "Eko Electric (EKEDC)"),
        ("aedc", "Abuja Electric (AEDC)"),
        ("ibedc", "Ibadan Electric (IBEDC)"),
        ("phed", "Port Harcourt Electric (PHED)"),
        ("kedco", "Kano Electric (KEDCO)"),
        ("eedc", "Enugu Electric (EEDC)"),
        ("bedc", "Benin Electric (BEDC)"),
    ]
]

EDUCATION_PROVIDERS: list[BillProvider] = [
    {
        "code": "jamb",
        "name": "JAMB",
        "category": "education",
        "products": [
            {
                "code": "jamb_utme",
                "name": "UTME e-PIN (With Mock)",
                "price": Decimal("7700.00"),
                "subtitle": "Profile code required",
            },
            {
                "code": "jamb_utme_nomock",
                "name": "UTME e-PIN (No Mock)",
                "price": Decimal("6200.00"),
                "subtitle": "Profile code required",
            },
            {
                "code": "jamb_de",
                "name": "Direct Entry e-PIN",
                "price": Decimal("5700.00"),
                "subtitle": "Profile code required",
            },
        ],
    },
    {
        "code": "waec",
        "name": "WAEC",
        "category": "education",
        "products": [
            {
                "code": "waec_result",
                "name": "WAEC Result Checker PIN",
                "price": Decimal("3500.00"),
                "subtitle": "Instant PIN + serial number",
            },
            {
                "code": "waec_gce",
                "name": "WAEC GCE Registration PIN",
                "price": Decimal("27000.00"),
                "subtitle": "Private candidates registration",
            },
        ],
    },
    {
        "code": "neco",
        "name": "NECO",
        "category": "education",
        "products": [
            {
                "code": "neco_token",
                "name": "NECO Result Token",
                "price": Decimal("1200.00"),
                "subtitle": "Instant result checking token",
            },
        ],
    },
    {
        "code": "nabteb",
        "name": "NABTEB",
        "category": "education",
        "products": [
            {
                "code": "nabteb_result",
                "name": "NABTEB Result Checker",
                "price": Decimal("1000.00"),
                "subtitle": "Instant PIN + serial number",
            },
        ],
    },
]

TELECOM_PROVIDERS: list[BillProvider] = [
    {
        "code": code,
        "name": name,
        "category": "airtime",
        "products": [
            {
                "code": "airtime_vtu",
                "name": "Airtime VTU",
                "price": None,
                "subtitle": "Instant mobile recharge",
            },
        ],
    }
    for code, name in [
        ("mtn", "MTN"),
        ("airtel", "Airtel"),
        ("glo", "Glo"),
        ("9mobile", "9mobile"),
    ]
]

DATA_PROVIDERS: list[BillProvider] = [
    {
        "code": code,
        "name": name,
        "category": "data",
        "products": [
            {
                "code": f"{code}_500mb",
                "name": "500MB · 7 days",
                "price": Decimal("300.00"),
                "subtitle": "Weekly bundle",
            },
            {
                "code": f"{code}_1gb",
                "name": "1GB · 30 days",
                "price": Decimal("500.00"),
                "subtitle": "Monthly bundle",
            },
            {
                "code": f"{code}_2gb",
                "name": "2GB · 30 days",
                "price": Decimal("1000.00"),
                "subtitle": "Monthly bundle",
            },
            {
                "code": f"{code}_5gb",
                "name": "5GB · 30 days",
                "price": Decimal("2500.00"),
                "subtitle": "Monthly bundle",
            },
            {
                "code": f"{code}_10gb",
                "name": "10GB · 30 days",
                "price": Decimal("4500.00"),
                "subtitle": "Heavy usage bundle",
            },
        ],
    }
    for code, name in [
        ("mtn", "MTN"),
        ("airtel", "Airtel"),
        ("glo", "Glo"),
        ("9mobile", "9mobile"),
    ]
]

ALL_PROVIDERS: list[BillProvider] = [
    *ELECTRICITY_PROVIDERS,
    *EDUCATION_PROVIDERS,
    *TELECOM_PROVIDERS,
    *DATA_PROVIDERS,
]


def find_product(
    category: str, provider_code: str, product_code: str
) -> tuple[BillProvider, BillProduct] | None:
    for provider in ALL_PROVIDERS:
        if provider["category"] == category and provider["code"] == provider_code:
            for product in provider["products"]:
                if product["code"] == product_code:
                    return provider, product
    return None
