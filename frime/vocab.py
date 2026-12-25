"""Ordinary words. In a question about a password, a word that is NOT here could be
the password itself, so the question stays away from the model (FR-50).
Built from the app's own texts and knowledge base plus common English and Cebuano."""

COMMON_WORDS = frozenset("""
a-z aasikaso abli about above accents access account accounting actions add address
admin administrator affected after agad again against ago ai ai's airplane akin aking
ako ako'g akong alam alert alias aliases all also always am amo among an anang and anda
ang ani ania annotations ano another answer anumang any anyone anything anytime app
append approval approver are area aren't argao aron around arrive art article articles
as asa asap ask asked asking asks asleep asset assigned assignee assigns assistant
associate at attachment attend away ay ayaw ayos azure ba back bad bag-o bago bakit base
batteries battery bbc be because been beeps before behind being belongs below best
between big bisan bisaya bitaw black blangko blank blocked bluebird bluetooth body
booking bool boot both break broken browser building bumubukas buong business but button
bw bwf by cable cafe calling camera can can't cancel cannot caps cargo cartridge case
cashier cat categories category cctv ceb cellphone change changed changes changing
characters chat check check-in checked checkin checking checkout choose chose class
classify clear clerk click close closer cloud co-worker coast code coiled combining
combo come comes coming comment common communications compile computer computers concept
concepts concierge confirm conn connect connected connection consolacion continue
coordinator cord corporate corporation could couldn't count counts cover covers cpu
create created critical cursor dalawang dali dataclass dataclasses datetime day dayon
days dead dec decision def delete deleted department dept description desk details
detalye detect device devices dial diay dict did didn't didto dili din dinhi direction
directly director direkta diri display dito do does doesn't doing don't done doon down
downloads due duha during dvr dy e-mail each easy elif else email emails emails'
emergency empleyado employees en ends endswith engineering english enough entire
enumerate equipment er error ers es escalate even every everybody everyone everything
excel execute extension facing faded fails false fan fanned farm farms fault faults
fd-pr- fetchone few field file filed files find findall finds firmly first fix fixed
fixes floor fold folders folio following followup footage for forget forgot forgotten
format forwarders fr- freeze frime from front frozen full full' future gamiton gana gani
ganitong gcfc general gently get gets getting gi-atiman gi-check gi-file gi-log gi-type
gibutang gihapon gihatag gikan giovanni gisi gisulat gitangtang give given glad go goes
going gone good got gothong great greeting grinding guba guesses guest guest-facing
guests gumagana gumana gumawa gyud had hanapin handling hands handset hang hardware has
have haven't having hawak hdmi he head heads hear hello help her here here's hi high
hihingin him hinay hindi hint his hit hits holds hotel housekeeping how hr hrd human
huwag i'll i'm i-check i-reopen i-reply i-reset i-send ibabaw id identity if ikapakita
ilisi im imong import imprinta in inaasikaso inbox ing ingna ingon ink input inside
install int internal internet interviews into intro invalid invented ipadala ipapasa
ipasa ipinapasa ipit is isa isang isinulat isip isn't issue isulti it it's itaas item
items ito itom its iya iyang jam jammed john join json junior just ka kaalaman kaayo
kabalaka kada kadalasang kagabii kahibalo kailan kailangan kailanman kalimot kami kamo
kana kanang kang kanus-a karon kasagaran kasi kay kaya kb kca keep keeping keeps kept
key keyboard keys keywords kinahanglan kinatibuk-ang kind kini kinsa know knowledge
knows ko kong kot kuma kumot kung kupas kuryente kw label lag lagging lahat lan landline
lang language languages laptop large last laundry len let libaong license light lights
ligtas like likod line lines link linya list load loading loads lobby location lock
locked log logged login long longest look looks low lower lowercase lowest luwas ma
maayo maayos mabagal mactan mag-on magdagdag magve-verify mahibaw mail mailbox
maipapakita maka maka-login maka-open maka-reset makakagawa makakapag-reset makatanggap
make malabo man manager mangayo manuel many mao mapped maps markers marketing matag
matching max may me meeting mensahe menu message messages mga mi-work micros middle
might mine minute minutes mis mis's misc mismo mo mo-add mo-atiman mo-on mo-print
mo-verify mode model modifier modifiers module mogana mogawas mong monitor monitor's
morag more most motawag mouse move moves mt much mugana mukhang mula muna must my myself
na na-check na-lock na-log na-notify naa naay naayo naayos nag nag-hang nag-jam naghimo
naghulat nagisi nagpi-print naipit nakaipit nakakita nakalimtan nakalimutan nako nakong
nalock naman name named names namin namo nanda nangayo napiit narito nawad-an ncc ncm
nearby need needs net network never new next nfkd ng nga ngano nganong ni night niini
nila nimo nindot no none normal normalize not note nothing notified notworking now
number numbers nvr of off offer office officer offline often og ok okay old on once one
online only open open' opened opera or oras order orders other our out outbox outlet
outlet's outlets outlook over overfill own pa paano pabx pag pag-usab page pakiusap
palihug palitan palm pangitaa pangkalahatang panglao pangungusap papel paper para pareho
pass password passwords patay pause pc pc's pcs pens people pero person person's
personal phone photo photocopy pick pieces pila pin pins plain please pls plug plz pms
po pod point pointer policy pop popping pops port pos posting power press presyo price
prices print printed printer printer's printers printers' printing printing' prints
priority problem problema procedure product products profile program progress' promo
prompt prompts prop properties property pud pull purchasing push put putting pw pwede
queue quota rank raw re read ready real rear reason reasons receipt receive receiver
receiving reef refill register reject rejected rejecting rejects reliable reload
reloaded removed reopen repeat replace replaced replies reply reports request requester
requests required reservation reservations reset resetting resibo resolution resolve
resort responding restart restaurant return returns right rin role room rooms roster
route routed router rules s- sa saan sab sabihan sabihin safe sagot salamat same sample
sar saved saw say says scan scanner scanners scissors scope score scr screen search
seaview seconds secure see seems select selected self send sending senior sent sentence
service set settings setup shake shared should show shown shows si side sige sige-sige
signal' sila silent simphony since sino sira site sites siya size sku sla slang slow
slowly small smaller smr so software solea solusyon some someone something sometimes
sorted sound source spare specialist spr sqlite srr ssid ssr st stack staff start
started status stay stays stem stemmer steps still stock stops stopwords str streaky
streaming strip strong stuck stuff sub subject such suffix sukad sulod supervisor
supplier sure svan switch switched symptoms sync synonyms system systems tabang tabangan
table tag tagalog taglish take takes talk tanan tapos tatawag tawag tawo team tech techs
telephone telepono tell terminal terminals test text than thank thanks that that's the
their them then there these they thing things think this those three through tibuok
ticket tickets tier ties time timedelta times tinanggal tinta tiny title tl to today tok
token tokens toks tone toner too tools torn toward tray tray's triage tried tries trisha
true trunk try trying tubag tulong tungod tuple turn tutulungan two type typed types
typing ubos ug ulit una under underneath unicodedata unlock unplug unsa unsaon unsay
until up update updates ups urgency urgent us usa usab usb use used user users uses
using usually verify very vga video vip wait waiting wala walang walay wall want warning
was way we weak webmail website websites week well were what what's when where whether
which while who whole why wi-fi wifi will window windows wins wireless with without
won't wont word words work worked working works workstation workstations would write
writer's written wrong wrote xerox yes yet you your yours yourself yung zoom
i otp pad event events tomorrow showing respond panel checker sir mam maam ma'am engr ugma
her his their getting asked lockout restart restarts hour hours karon
syncing sync synced ma-save save saved browser chrome edge hinay luya daghan stopped meet meets complexity
signal sulay try tried ko'g letters letter space katapusan gamay gikan naay bag-o human
caps lock ctrl alt del ipad iphone macos vpn keyboard personal correctly gi-type okay
gamit loops loop looping firefox fill fills filling rejects reject rejected prompt prompts autofill cellphone fo
twice thrice once panel
""".split())
