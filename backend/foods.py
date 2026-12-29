"""Knows that "AH kipfilet 500g", "2 kipfilets" and "chicken breast" are the same food.

Everything that has to be added or subtracted is first turned into grams, millilitres or
pieces. Where a food has a usual weight per piece, those convert into each other.
"""

import re
import unicodedata
from dataclasses import dataclass

# key | group | grams per piece | usual pack in g/ml (0: sold per piece) | names, Dutch and English
_TABLE = """
chicken breast|poultry|170|300|kipfilet,kipfilets,kipfiletblokjes,kipblokjes,chicken breast,chicken fillet,chicken breasts
chicken thigh|poultry|110|400|kippendij,kippendijen,kipdijfilet,kipdij,kippendijfilet,chicken thigh,chicken thighs
chicken|poultry|0|500|kip,kippenvleugels,kippenpoten,drumsticks,chicken wings,chicken,turkey,kalkoen,kalkoenfilet
minced meat|mince|0|500|gehakt,rundergehakt,half om half gehakt,kipgehakt,minced meat,ground beef,minced beef,mince,ground pork,ground chicken,ground turkey,beef mince
sausage|mince|90|360|worst,braadworst,saucijs,worstjes,sausage,sausages,chorizo vers
smoked sausage|meat|275|275|rookworst,smoked sausage
burger|mince|110|220|hamburger,hamburgers,beef burger,burger patty,burger patties
beef|meat|0|400|rundvlees,biefstuk,runderlappen,riblap,riblappen,sukade,sukadelappen,stoofvlees,beef,steak,stewing beef,biefstukpuntjes
pork|meat|0|400|varkensvlees,varkenshaas,speklap,speklappen,karbonade,procureur,pork,pork belly,pork loin,pulled pork
lamb|meat|0|400|lamsvlees,lamsrack,lamb
bacon|meat|0|150|spek,spekjes,ontbijtspek,spekreepjes,bacon,pancetta
ham|meat|0|150|ham,achterham,serranoham,prosciutto
chorizo|meat|0|200|chorizo,salami
salmon|fish|125|250|zalm,zalmfilet,zalmmoot,salmon,salmon fillet
tuna|canned|0|145|tonijn,tonijnstukken,tuna
white fish|fish|125|300|kabeljauw,koolvis,tilapia,pangasius,witvis,schol,visfilet,cod,haddock,white fish
shrimp|fish|0|250|garnalen,garnaal,gamba's,gambas,shrimp,prawns,prawn
mussels|fish|0|1000|mosselen,mussels
tofu|vega|0|375|tofu,tahoe
tempeh|vega|0|250|tempeh,tempe
veggie mince|vega|0|180|vegetarisch gehakt,vegagehakt,vega gehakt,plantaardig gehakt,veggie mince
falafel|vega|0|200|falafel
egg|egg|55|0|ei,eieren,eidooier,eidooiers,eiwit,egg,eggs,egg yolk,egg white,scharreleieren
milk|dairy|0|1000|melk,halfvolle melk,volle melk,magere melk,milk,whole milk,karnemelk,buttermilk
butter|dairy|0|250|boter,roomboter,butter,margarine
cream|dairy|0|250|slagroom,kookroom,room,cream,heavy cream,cooking cream,double cream
creme fraiche|dairy|0|200|creme fraiche,zure room,sour cream
yoghurt|dairy|0|1000|yoghurt,griekse yoghurt,yogurt,greek yoghurt,greek yogurt
quark|dairy|0|500|kwark,magere kwark,quark,huttenkase,cottage cheese,skyr
cheese|dairy|0|400|kaas,geraspte kaas,cheddar,goudse kaas,cheese,grated cheese,belegen kaas,jonge kaas,emmentaler,gruyere
mozzarella|dairy|125|125|mozzarella
parmesan|dairy|0|150|parmezaan,parmezaanse kaas,parmesan,parmigiano,grana padano,pecorino
feta|dairy|0|200|feta,witte kaas,geitenkaas,goat cheese,halloumi
cream cheese|dairy|0|200|roomkaas,zuivelspread,cream cheese,philadelphia,ricotta,mascarpone,kruidenkaas
onion|veg|100|1000|ui,uien,rode ui,rode uien,gele ui,onion,onions,red onion,yellow onion
shallot|veg|30|200|sjalot,sjalotten,sjalotje,shallot,shallots
spring onion|veg|15|100|bosui,bosuien,lente-ui,lente-uitjes,lenteui,bosuitjes,spring onion,spring onions,scallion,scallions,green onion,green onions
garlic|veg|5|0|knoflook,knoflookteen,knoflookteentje,knoflookteentjes,knoflooktenen,garlic,garlic clove,garlic cloves
ginger|veg|0|100|gember,gemberwortel,ginger,fresh ginger
tomato|veg|90|500|tomaat,tomaten,trostomaat,trostomaten,vleestomaat,tomato,tomatoes
cherry tomato|veg|12|250|cherrytomaat,romaatjes,cherrytomaten,cherrytomaatjes,snoeptomaat,snoeptomaatjes,snoeptomaten,cherry tomato,cherry tomatoes
bell pepper|veg|160|0|paprika,paprika's,rode paprika,groene paprika,gele paprika,puntpaprika,bell pepper,bell peppers,red pepper,red bell pepper,capsicum
chili|veg|15|0|chilipeper,rode peper,spaanse peper,chili,jalapeno,jalapenos,red chili,chilli
carrot|veg|80|500|wortel,wortels,wortelen,winterpeen,peen,bospeen,worteltjes,carrot,carrots
zucchini|veg|250|0|courgette,courgettes,zucchini
aubergine|veg|280|0|aubergine,aubergines,eggplant
cucumber|fragile|350|0|komkommer,komkommers,cucumber
broccoli|veg|400|0|broccoli,broccoliroosjes
cauliflower|veg|700|0|bloemkool,bloemkoolroosjes,cauliflower
cabbage|veg|900|0|witte kool,spitskool,rode kool,savooiekool,cabbage,chinese kool,paksoi,bok choy
leek|veg|200|0|prei,preien,leek,leeks
celery|veg|60|400|bleekselderij,selderij,celery,knolselderij
mushroom|veg|15|250|champignon,champignons,kastanjechampignons,paddenstoelen,mushroom,mushrooms,shiitake,portobello
green beans|veg|0|400|sperziebonen,haricots verts,boontjes,snijbonen,green beans
peas|veg|0|450|doperwten,erwten,erwtjes,peas,garden peas,peultjes,sugar snaps,edamame
corn|canned|0|300|mais,maiskorrels,corn,sweetcorn,sweet corn
pumpkin|veg|1000|0|pompoen,flespompoen,pompoenblokjes,pumpkin,butternut squash
beetroot|veg|150|500|biet,bieten,bietjes,rode bieten,beetroot,beets
spinach|leafy|0|300|spinazie,spinach
lettuce|leafy|300|0|sla,ijsbergsla,romaine sla,little gem,kropsla,slamix,gemengde sla,lettuce,salad leaves
rocket|leafy|0|75|rucola,rocket,arugula
kale|leafy|0|300|boerenkool,kale,andijvie,endive
fresh herbs|leafy|0|20|peterselie,koriander,basilicum,bieslook,munt,dille,parsley,cilantro,coriander leaves,fresh coriander,fresh basil,basil leaves,chives,mint,dill,verse basilicum
potato|potato|130|1000|aardappel,aardappelen,aardappels,krieltjes,krielaardappelen,potato,potatoes,baby potatoes
sweet potato|potato|250|0|zoete aardappel,zoete aardappelen,sweet potato,sweet potatoes
fries|frozen|0|750|friet,patat,frites,ovenfriet,fries,french fries
avocado|fragile|170|0|avocado,avocado's,avocados,guacamole
lemon|fruit|100|0|citroen,citroenen,lemon,lemons,citroensap,lemon juice
lime|fruit|65|0|limoen,limoenen,lime,limes,limoensap,lime juice
apple|fruit|170|1000|appel,appels,apple,apples
banana|fruit|120|0|banaan,bananen,banana,bananas
orange|fruit|180|0|sinaasappel,sinaasappels,mandarijn,mandarijnen,orange,oranges
berries|fruit|0|250|aardbei,aardbeien,blauwe bessen,frambozen,bosvruchten,strawberries,blueberries,raspberries,berries
mango|fruit|300|0|mango,mango's,ananas,pineapple
rice|rice|0|1000|rijst,basmatirijst,zilvervliesrijst,pandanrijst,risottorijst,jasmijnrijst,sushirijst,rice,basmati rice,jasmine rice,arborio rice
pasta|pasta|0|500|pasta,spaghetti,penne,macaroni,fusilli,tagliatelle,farfalle,lasagnebladen,lasagne,linguine,orzo,rigatoni
noodles|pasta|0|250|noedels,noodles,mie,eiermie,mihoen,ramen,udon
couscous|pasta|0|500|couscous,bulgur,quinoa
gnocchi|pasta|0|500|gnocchi,tortellini,ravioli
bread|bread|35|800|brood,boterham,boterhammen,bread,sourdough,toast,sneetjes brood
buns|bread|60|0|broodjes,hamburgerbroodjes,bolletjes,pitabroodjes,pita,naan,naanbrood,burger buns,buns,stokbrood,baguette,ciabatta
wraps|bread|60|0|wrap,wraps,tortilla,tortilla's,tortillas,tortillawraps
puff pastry|frozen|45|450|bladerdeeg,puff pastry,filodeeg,pizzadeeg,pizza dough
breadcrumbs|pantry|0|300|paneermeel,broodkruim,panko,breadcrumbs
flour|pantry|0|1000|bloem,tarwebloem,volkorenmeel,meel,zelfrijzend bakmeel,flour,all-purpose flour,plain flour
cornstarch|pantry|0|400|maizena,maiszetmeel,aardappelzetmeel,cornstarch,cornflour,corn starch
sugar|pantry|0|1000|suiker,basterdsuiker,rietsuiker,kristalsuiker,poedersuiker,sugar,brown sugar,caster sugar,icing sugar
baking powder|spice|0|80|bakpoeder,baking powder,baksoda,zuiveringszout,baking soda,gist,yeast
oats|pantry|0|500|havermout,havervlokken,oats,rolled oats,oatmeal
honey|pantry|0|350|honing,honey,ahornsiroop,maple syrup
cocoa|pantry|0|250|cacao,cacaopoeder,cocoa,cocoa powder
chocolate|pantry|0|200|chocolade,pure chocolade,chocolate,chocolate chips,dark chocolate
peanut butter|pantry|0|350|pindakaas,peanut butter
nuts|pantry|0|200|noten,walnoten,cashewnoten,pinda's,amandelen,nuts,walnuts,cashews,peanuts,almonds,pijnboompitten,pine nuts
canned tomatoes|canned|0|400|tomatenblokjes,gepelde tomaten,passata,gezeefde tomaten,canned tomatoes,diced tomatoes,crushed tomatoes,chopped tomatoes,tomato sauce,tomatensaus,pastasaus
tomato paste|canned|0|70|tomatenpuree,tomato paste,tomato puree
coconut milk|canned|0|400|kokosmelk,coconut milk,kokosroom,coconut cream
kidney beans|canned|0|400|kidneybonen,bruine bonen,zwarte bonen,witte bonen,kidney beans,black beans,white beans,beans
chickpeas|canned|0|400|kikkererwten,chickpeas
lentils|canned|0|400|linzen,lentils,red lentils,rode linzen
stock cube|spice|10|0|bouillonblokje,bouillonblokjes,bouillontablet,stock cube,bouillon cube,bouillon
stock|canned|0|400|groentebouillon,kippenbouillon,runderbouillon,chicken stock,vegetable stock,beef stock,chicken broth,stock,broth,fond
oil|oil|0|750|olie,olijfolie,zonnebloemolie,arachideolie,frituurolie,sesamolie,kokosolie,oil,olive oil,vegetable oil,sunflower oil,sesame oil,bakspray,cooking spray
vinegar|oil|0|500|azijn,wittewijnazijn,balsamico,balsamicoazijn,vinegar,rice vinegar,balsamic vinegar
soy sauce|sauce|0|250|sojasaus,ketjap,ketjap manis,soy sauce,oestersaus,oyster sauce,vissaus,fish sauce
mayonnaise|sauce|0|450|mayonaise,mayo,mayonnaise,fritessaus,yogonaise
ketchup|sauce|0|500|ketchup,tomatenketchup
mustard|sauce|0|250|mosterd,mustard
pesto|sauce|0|190|pesto,groene pesto,rode pesto
chili sauce|sauce|0|250|sambal,sambal oelek,sriracha,chilisaus,sweet chili,hot sauce,harissa,gochujang
curry paste|sauce|0|100|currypasta,boemboe,curry paste
sauce|sauce|0|300|bbq saus,barbecuesaus,bbq sauce,worcestersaus,worcestershire sauce,hummus
salt|spice|0|500|zout,zeezout,salt,sea salt
pepper|spice|0|50|peper,zwarte peper,pepper,black pepper,witte peper
spices|spice|0|40|paprikapoeder,komijn,komijnpoeder,kurkuma,kerriepoeder,kerrie,kaneel,oregano,tijm,rozemarijn,laurier,laurierblad,nootmuskaat,knoflookpoeder,uienpoeder,italiaanse kruiden,chilipoeder,chilivlokken,korianderpoeder,garam masala,kipkruiden,gehaktkruiden,taco kruiden,vanille,vanillesuiker,vanille-extract,paprika powder,smoked paprika,cumin,turmeric,curry powder,cinnamon,thyme,rosemary,bay leaf,nutmeg,garlic powder,onion powder,italian seasoning,chili powder,chili flakes,ground coriander,vanilla,vanilla extract,cajun
water|water|0|0|water,ijs,ijsblokjes,ice cubes,kokend water
wine|drink|0|750|wijn,witte wijn,rode wijn,wine,white wine,red wine,bier,beer
juice|drink|0|1000|sap,appelsap,sinaasappelsap,juice,orange juice,cola,frisdrank
coffee|drink|0|500|koffie,coffee,thee,tea,espresso
household|household|0|0|wasmiddel,afwasmiddel,toiletpapier,keukenrol,schoonmaakmiddel,shampoo,tandpasta,vaatwastabletten,statiegeld,emballage,draagtas,tasje,plastic tas,zeep,deposit,shopping bag
"""

_DENSITY = {  # grams per millilitre, for spoons and cups; everything else counts as 1
    "flour": 0.55, "cornstarch": 0.55, "sugar": 0.85, "oats": 0.4, "rice": 0.85,
    "breadcrumbs": 0.4, "cheese": 0.45, "parmesan": 0.45, "cocoa": 0.45, "spices": 0.5,
    "fresh herbs": 0.2, "nuts": 0.55, "spinach": 0.15, "baking powder": 0.9, "pasta": 0.45,
    "couscous": 0.75, "chocolate": 0.65, "berries": 0.6,
}  # fmt: skip

AISLES = {
    "produce": "veg leafy fragile fruit potato",
    "meat": "poultry mince meat fish vega",
    "dairy": "dairy egg",
    "bread": "bread",
    "pantry": "rice pasta pantry canned",
    "seasoning": "oil sauce spice",
    "frozen": "frozen",
    "drinks": "drink water",
    "other": "other household",
}
AISLE_OF = {group: aisle for aisle, groups in AISLES.items() for group in groups.split()}
# Always around in small amounts. The list asks to check these instead of telling to buy them.
STAPLES = {"salt", "pepper", "oil", "spices", "water", "sugar", "vinegar", "stock cube"}


@dataclass(frozen=True)
class Food:
    key: str
    group: str
    piece_g: float = 0
    pack: float = 0


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("’", "'")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' -]", " ", text)).strip()


FOODS: dict[str, Food] = {}
_ALIASES: dict[str, Food] = {}
for _line in _TABLE.strip().splitlines():
    _key, _group, _piece, _pack, _names = _line.split("|")
    FOODS[_key] = Food(_key, _group, float(_piece), float(_pack))
    for _name in [_key, *_names.split(",")]:
        _ALIASES.setdefault(_plain(_name), FOODS[_key])
_LONGEST_WORDS = max(len(alias.split()) for alias in _ALIASES)

_NOISE = re.compile(
    r"\b(ah|jumbo|lidl|aldi|plus|dirk|bio|biologische?|organic|verse?|fresh|grote?|kleine?|large|"
    r"small|medium|middelgrote|fijngesneden|gesneden|gehakte|chopped|diced|sliced|geraspte?|"
    r"grated|gesnipperde?|naturel|excellent|terra|stuks?|optioneel|optional|naar smaak|to taste)\b"
)


def find_food(name: str, hint: str = "") -> Food:
    """The best match for a name, else a food of its own named after the cleaned text."""
    for text in (name, hint):
        if match := _lookup(_plain(text)):
            return match
    cleaned = re.sub(r"[\d.,]+\s*(kg|g|gr|ml|l|cl|x)?\b", " ", _plain(name))
    cleaned = re.sub(r"\s+", " ", _NOISE.sub(" ", cleaned)).strip(" -'")
    return Food(cleaned or _plain(name) or "?", "other")


def _lookup(text: str) -> Food | None:
    words = re.sub(r"\d+[a-z]*", " ", text).split()
    for size in range(min(_LONGEST_WORDS, len(words)), 0, -1):
        # The last words say most: "tomaten soep" is a soup, "rode ui" is an onion.
        for start in range(len(words) - size, -1, -1):
            if match := _ALIASES.get(" ".join(words[start : start + size])):
                return match
    # Dutch glues words together: "zalmfilets", "kipfiletreepjes".
    for word in reversed(words):
        starts = [a for a in _ALIASES if len(a) >= 5 and word.startswith(a)]
        if starts:
            return _ALIASES[max(starts, key=len)]
    return None


# --- Amounts ----------------------------------------------------------------

_UNITS: dict[str, tuple[str, float]] = {}
for _names, _base, _factor in (
    ("g gr gram grams gramme", "g", 1),
    ("kg kilo kilogram", "g", 1000),
    ("mg", "g", 0.001),
    ("oz ounce ounces ons", "g", 28.35),
    ("lb lbs pound pounds", "g", 453.6),
    ("ml milliliter millilitre", "ml", 1),
    ("cl", "ml", 10),
    ("dl", "ml", 100),
    ("l liter litre liters litres", "ml", 1000),
    ("el eetlepel eetlepels tbsp tablespoon tablespoons", "ml", 15),
    ("tl theelepel theelepels tsp teaspoon teaspoons", "ml", 5),
    ("cup cups kop kopje kopjes", "ml", 240),
    ("pcs pc piece pieces stuk stuks st x teen teentje teentjes tenen clove cloves "
     "sneetje sneetjes slice slices plak plakjes", "pcs", 1),
    ("pack packs pak pakje pakjes zak zakje blik blikje blikjes can cans tin tins pot potje "
     "jar bakje fles bottle bag", "pack", 1),
    ("bol bollen bulb bulbs", "bulb", 1),
    ("snuf snufje pinch scheutje scheut dash handje handvol handful takje takjes sprig sprigs "
     "bos bosje bunch", "some", 1),
):  # fmt: skip
    for _name in _names.split():
        _UNITS[_name] = (_base, _factor)
_UNITS["ons"] = ("g", 100)  # the Dutch one


def to_base(qty: float | None, unit: str, food: Food) -> tuple[float, str] | None:
    """In g, ml or pcs. None when no amount can be made of it ("a pinch of salt")."""
    if not qty or qty < 0:
        return None
    base, factor = _UNITS.get(unit.strip(" .").casefold(), ("pcs", 1) if not unit else ("some", 1))
    if base == "pack":
        return (qty * food.pack, _pack_unit(food)) if food.pack else (qty, "pcs")
    if base == "bulb":
        return qty * (10 if food.key == "garlic" else 1), "pcs"
    if base == "some":
        return None
    amount = qty * factor
    if base == "ml" and food.key in _DENSITY:
        return amount * _DENSITY[food.key], "g"
    return amount, base


def _pack_unit(food: Food) -> str:
    fluid = {"milk", "cream", "yoghurt", "stock", "coconut milk"}
    return "ml" if food.group in ("oil", "drink") or food.key in fluid else "g"


def convert(qty: float, unit: str, to: str, food: Food) -> float | None:
    if unit == to:
        return qty
    if {unit, to} == {"g", "ml"}:
        return qty  # close enough for sauces and dairy
    if unit == "pcs" and food.piece_g:
        return qty * food.piece_g
    if to == "pcs" and food.piece_g:
        return qty / food.piece_g
    return None


_FRACTIONS = {"½": ".5", "¼": ".25", "¾": ".75", "⅓": ".333", "⅔": ".667", "⅛": ".125"}
_AMOUNT = r"\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?"
_LINE = re.compile(
    rf"^\s*(?:ca\.?|circa|about|ongeveer)?\s*(?P<a>{_AMOUNT})(?:\s*(?:-|–|à|tot|to)\s*(?P<b>{_AMOUNT}))?"
    rf"\s*(?P<unit>[^\W\d_]+)?\.?\s*(?P<rest>.*)$"
)


def parse_line(line: str) -> dict:
    """ "250 g kipfilet, in blokjes" -> amount, unit, name and note."""
    line = re.sub(r"^[\s•*▢☐·–-]+", "", line).strip()
    for sign, value in _FRACTIONS.items():
        line = re.sub(rf"(\d+)\s*{sign}", lambda m, v=value: m[1] + v, line).replace(sign, "0" + value)
    line = re.sub(r"\b(\d+)\s+(\d)/(\d)\b", lambda m: str(int(m[1]) + int(m[2]) / int(m[3])), line)
    qty, unit, name = None, "", line
    if match := _LINE.match(line):
        qty = _number(match["b"] or match["a"])
        word = (match["unit"] or "").casefold()
        if word in _UNITS and match["rest"]:
            unit, name = word, match["rest"]
        else:
            name = f"{match['unit'] or ''} {match['rest']}".strip()
    name, _, note = name.partition(",")
    if inside := re.search(r"\(([^)]*)\)", name):
        note = "; ".join(filter(None, [inside[1], note.strip()]))
        name = name.replace(inside[0], " ")
    name = re.sub(r"^(of|van)\s+", "", re.sub(r"\s+", " ", name).strip(), flags=re.I)
    return {"qty": qty, "unit": unit, "name": name or line, "note": note.strip()}


def _number(text: str) -> float:
    top, _, bottom = text.replace(",", ".").partition("/")
    return round(float(top) / (float(bottom) or 1), 3) if bottom.strip() else float(top)


_SIZE = re.compile(
    r"(?:(?P<n>\d+)\s*x\s*)?(?P<size>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|gr|g|ml|cl|l|ltr|liter)\b", re.I
)
_COUNT = re.compile(r"\b(\d{1,3})\s*(?:st|stuks?|x)\b", re.I)


def pack_amount(name: str, count: float, food: Food) -> tuple[float, str, bool]:
    """What a line on a receipt adds to the stock, and whether the pack size is a guess."""
    if size := _SIZE.search(name):
        unit = {"ltr": "l"}.get(size["unit"].lower(), size["unit"].lower())
        each = _number(size["size"]) * float(size["n"] or 1)
        qty, base = to_base(each * count, unit, Food(food.key, food.group)) or (count, "pcs")
        return qty, base, False
    if pieces := _COUNT.search(name):
        return float(pieces[1]) * count, "pcs", False
    if food.key == "egg":
        return 10 * count, "pcs", True
    if food.key == "garlic":
        return 10 * count, "pcs", True
    if food.pack:
        return food.pack * count, _pack_unit(food), True
    return count, "pcs", False
