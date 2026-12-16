"""Build the offline illustrated guide from the same hosted installer session."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

if os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted" or os.environ.get("GITHUB_ACTIONS")!="true":
    raise SystemExit("This guide is assembled on hosted GitHub runners only")

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ROOT=Path(os.environ["RUNNER_TEMP"])/"manual"
RECORD=json.loads((ROOT/"desktop.json").read_bytes())
BUILD=os.environ["GITHUB_SHA"]
RUN=os.environ["GITHUB_RUN_ID"]
REPO="https://github.com/"+os.environ["GITHUB_REPOSITORY"]
VERSION=RECORD["version"]
SETUP=RECORD["setup_sha256"]
SIGNED=os.environ.get("WINDOWS_SIGNED")=="true"
assert RECORD["synthetic"] is True and RECORD["private_library_accepted"] is False
assert RECORD["commit"]==BUILD and RECORD["run"]==RUN and SETUP==os.environ["SETUP"]
assert re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+(?:-rc[.][0-9]+)?",VERSION)
assert re.fullmatch("[0-9a-f]{64}",SETUP)
SOURCE=ROOT/"screens"
assert hashlib.sha256((SOURCE/"index.html").read_bytes()).hexdigest()==RECORD["gallery_sha256"]
for name,sha in RECORD["screenshots"].items():
    assert re.fullmatch("[a-z0-9-]+[.]png",name) and hashlib.sha256((SOURCE/name).read_bytes()).hexdigest()==sha
DIST=ROOT/"dist"
DIST.mkdir()
PROOF=ROOT/"proof"
PROOF.mkdir()
PREVIEW=ROOT/"render"
PREVIEW.mkdir()
OUTPUT=DIST/("FishToxicology-Guide-"+VERSION+".pdf")
TITLE="FishToxicology  "+VERSION
URL=REPO+"/actions/runs/"+RUN

PAGES=[
    ("INSTALLATION","安装和首次使用","安装后直接打开示例库。个人资料和研究数据库需要另行接入。",
     "home","初次打开时，可从示例、新建、接入已有资料或备份恢复开始。",
     [("安装前",("安装包有 Windows 发布者签名。核对文件属性、发布者和 SHA-256。" if SIGNED else
       "此 Windows x64 候选版尚无可信发布者签名。请核对来源和第 9 页的安装包摘要。若不一致，停止安装。")),
      ("从哪里打开","运行同版 Setup 安装程序，从 Windows 开始菜单打开 FishToxicology。浏览器会打开本机页面。无需另装 Python 或 AI 插件。"),
      ("第一次查询","选“打开示例库”，进入 Search，在物质列表中打开“示例物质 A”。查看一条记录后切到 Network，沿关系查看来源。示例仅供熟悉操作。"),
      ("接入资料","已有原件先备份。新建资料库时，选择独立的可写文件夹。已有整库 ZIP 且保留了原摘要时，可从首页恢复。")]),
    ("DATA & VERSIONS","按需下载和断点续传","从 Downloads 进入。首次使用先选择查询所需的一类资料，避免占满磁盘。",
     "estimate-partial","示例中有一项来源拒绝访问，已取得估算的来源可以单独处理。容量为模拟值。",
     [("先看范围","先检查已有资料。未接入的来源会收起。可按需获取 PubChem 同义词、分子结构、BioAssay、EPA ECOTOX、Reactome 与 GOA。基础库、全文另需许可和介质。"),
      ("核对空间","同一卷顺序下载共用 15 GiB 余量。PubChem 估算已计入临时建索引的空间，最终留存的索引另计。改选来源或换盘后重新估算。"),
      ("处理失败项","可只重试未估算项，或确认先处理可用项。遇到来源拒绝访问时核对授权。ECOTOX 可接入有权使用的原始日期 ZIP 与可信摘要。"),
      ("中断以后","在任务记录中继续。每个分块先核对再复用，速度只计新数据。仅支持整份传输的文件需要重下。原件下载后还要建索引，看到“已可查询”再打开查询。")]),
    ("SEARCH","找到记录，核对它的来源","先确定检索范围。需要比较实验时，回到具体记录核对物种、条件和单位。",
     "catalog-search","示例库的物质目录。表头上方显示来源表与版本标识。",
     [("选目录","在 Search 左栏选择物质、实验、物种、指标、通路或文献。按名称、类别和物种筛选。用右侧省略号查看关键词覆盖的字段和可显示的列。"),
      ("看原记录","打开物质，点 Read evidence 查看记录与条件。保留来源名、原始编号、版本及引文。遇到同名、盐型或混合物，先核对身份。"),
      ("调整表格","拖动表头分隔线，或聚焦后按左右方向键调整列宽。双击或按 Home 还原。同一工作区可返回先前的筛选和列表位置。"),
      ("没有结果","按编号可转到“快速查询”。查别名时使用完整名称。需要跨表或按原始字段检索，选择“来源与筛选”。个人文档单独检索。")]),
    ("COMPARE","判断哪些实验可以比较","先看读取是否完整，再比较原值。缺项、零值和未核对记录含义不同。",
     "catalog-comparison","记录按物质交替显示，行序不代表实验配对。单位与复核状态按原资料保留。",
     [("选择物质","在 Substances 勾选两项或更多，点 Compare。可跨页勾选。在“资料概览”检查各项读取状态，读取失败时只重试未读资料。"),
      ("对照条件","在“记录与条件”里选资料类型。展开核对项，比较物种、指标、时长和浓度等字段，检查缺项与报告单位。程序保留原值，不代为换算。"),
      ("追到出处","点击物质名称回看该记录，再返回比较。分栏比较可选“只看差异字段”。已保存预测、历史笔记和实验资料分开阅读。"),
      ("导出结果","CSV 随当前标签与筛选范围导出。未读完时只含已读部分。若需全部匹配记录，请回到 Search 核对条件，再从 Export 选择范围。")]),
    ("NETWORK","从两种物质看共同关联","全库概览按来源分层取样。先看当前加载范围，再读物质之间共同连接的对象。",
     "network-common","按证据类型筛选后，突出显示两种示例物质共同连接的对象。",
     [("定位对象","可从 Search 的详情进入关系图，也可打开 Network 后在“观测内物质”查名称或编号。选中对象，展开关系，沿相邻记录核对原始字段。"),
      ("筛选关系","展开“筛选关系”，选择物种、实验指标或证据类型。在“共同关联”加入 2 至 6 种物质，查看这些物质的观测都关联的物种、指标或来源。"),
      ("没有共同项","可先展开物质的相邻关系或放宽条件。需要核对完整观测范围时，在“资料范围”打开完整观测关系图。此入口需要配套的观测索引。"),
      ("解释边界","概览中的间距、大小和连线不能说明风险高低、效应量或因果关系。共同连接的观测也可能来自完全不同的实验条件。")]),
    ("NETWORK / EXPORT","保存探索过程和研究图件","需要继续研究时保存探索记录。需要在文档中展示当前画面时导出图件。",
     "network-figure","从当次安装版导出的高清 PNG。图中标明了范围、图例和版本。",
     [("继续探索","在全库图的“画布设置”点“保存探索记录”。回到同一资料版本，选择“导入布局或探索”。程序按当前库重新读取记录，恢复视口、展开与筛选。"),
      ("文件格式","在“导出研究图件”中选择高清 PNG 或 SVG。前者便于直接插入文档，后者适合缩放。若需进一步分析，可在筛选图导出关系 CSV 或 JSON。"),
      ("解读数量","区分目录、已加载和已绘制的关系。大图可能只提交部分关系绘制。当前视口还会裁切画布边缘。结合筛选条件和来源再引用。"),
      ("分享前","检查图中标签、筛选内容与探索记录中的检索词和对象标识。仅分享有权公开的部分。图件和布局都不能还原资料库。")]),
    ("MIGRATION","换一块资料盘，原库先保留","同一台电脑换盘时，可直接复制启用资料和符合条件的下载断点。换电脑请看下一页。",
     "migration-preview","复制前查看启用文件、可携带断点、空间预算和目标盘。示例目录来自临时环境。",
     [("选新位置","在 Data & versions 的“本地维护”选“迁移资料库”。选择另一块盘的现有上级文件夹。程序将新建 FishToxicology-Library，同名目录会阻止复制。"),
      ("确认范围","核对文件数、断点、目标容量和 128 MiB 复制余量。下载与建索引所需空间另计。选择同一卷会增加该卷占用。"),
      ("核对后切换","点击“复制并核验”。若发生中断，从原任务继续，已复制的文件会重新核对。完成后原库仍在使用，点“切换到新库”，再查一条熟悉的记录。"),
      ("继续下载","在新库重新选择同一来源。程序仅复用版本匹配且逐块核验通过的内容。历史版本、旧清单、未登记文件、既有导出和任务历史需另存。")]),
    ("BACKUP & RECOVERY","换机、核验与局部修复","完整备份需要保留 ZIP 和独立保存的 SHA-256。原件保留到接收端核验完成。",
     "reception","恢复后尚未重启时的回执。请完全退出并重新打开，再核验接收范围。",
     [("备份","在个人库选“备份当前库”，换盘后重选目标。在任务记录中另存摘要。ZIP 包含当前启用的登记文件和索引。另存管理记录、断点、历史版本和研究成果。"),
      ("换机","在接收机的空库点“恢复整库 ZIP”。输入原摘要，核对组件与版本。恢复后完全退出，移开备份介质再打开。表格或文件选集不能替代完整 ZIP。"),
      ("离线核验","点“核验当前库”。查看逐文件结果、已启用组件、查询与导出回读。仅有归档时只核对文件。另查常用文献、关系图和导出，确认需要的资料都已带走。"),
      ("只修复异常","有匹配的完整备份和可信摘要时，在恢复窗口选“仅修复异常文件”。程序复用健康原件，另存异常文件的修复副本和必要配套索引，再切换版本。")]),
    ("SUPPORT","升级、卸载与反馈","请先在“本地维护”备份管理记录，并单独备份资料库。安装目录与资料库相互独立。",
     "removal-info","卸载入口属于所选程序版本。示例中的 Windows 用户目录会因账号而异。",
     [("升级前后","从页头或通知区域完全退出。不同版本共用管理记录，一次只运行一个。若提示管理记录损坏，保留原目录，退出后从开始菜单打开“恢复管理记录”。"),
      ("卸载","从开始菜单、Windows 已安装的应用或安装目录运行 Uninstall.exe。保留资料库、管理记录和导出。旧便携版需使用对应版本的工具。"),
      ("反馈","在任务记录预览诊断摘要，确认后只提供必要的版本、错误代码与复现步骤。请勿上传原件、文献、完整日志或私人路径。")]),
    ("QUICK START","Using the desktop app","Windows x64   /   The interface is primarily in Chinese. Screenshots use synthetic data.",
     "network","Network shows a sample. Select an object and open a source record to inspect its evidence.",
     [("Install","Match the installer SHA-256 on page 9 to this build. "+("Verify the Windows publisher." if SIGNED else
        "This candidate has no trusted Windows publisher signature.")+" Open FishToxicology from Start. Choose 打开示例库 to try the example."),
      ("Research","Select two substances in Search and click Compare. Check units, species, duration and reading status. Network connections alone cannot establish causality. Use 画布设置 to save an exploration or export PNG and SVG."),
      ("Your library","Use Data & versions to create or attach a library. Research data is separate. Check permissions, disk space and selected sources before downloading. Resume interrupted work from 任务记录."),
      ("Recovery","Save a full ZIP and its digest separately. Restore to an empty library, exit, disconnect the backup and reopen. Run 核验当前库 before retiring originals. Choose 退出软件 to exit. Uninstall.exe keeps registered data.")])
]

INK="#213846"
BLUE="#087790"
TEXT="#324C59"
LIGHT="#C9DBE1"
MUTED="#506C7A"
W,H=A4
X=40
WIDTH=W-2*X
FONT="/usr/share/fonts/truetype/"
pdfmetrics.registerFont(TTFont("Text",FONT+"wqy/wqy-microhei.ttc",subfontIndex=0))
pdfmetrics.registerFont(TTFont("Latin",FONT+"dejavu/DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Bold",FONT+"dejavu/DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Mono",FONT+"dejavu/DejaVuSansMono.ttf"))
logo=Path(__file__).resolve().parents[1]/"desktop/ui/medaka-filled.png"
c=Canvas(str(OUTPUT),pagesize=A4,pageCompression=1,invariant=1)
c.setTitle("FishToxicology | 使用指南 / Desktop guide | "+VERSION)
c.setAuthor("FishToxicology")
c.setSubject("Windows x64 / "+BUILD)
c.setCreator("FishToxicology desktop guide")

def width(s,font,size):
    return pdfmetrics.stringWidth(s,font,size)


def text(x,y,s,size=10,color=TEXT,font="Text",right=False):
    extent=width(s,font,size)
    left=x-extent if right else x
    assert left>=X-1 and left+extent<=W-X+1 and 13<=y<=H-10,(s,left,y,extent)
    c.setFillColor(HexColor(color))
    c.setFont(font,size)
    c.drawString(left,H-y,s)


def line(y,color=LIGHT):
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(.55)
    c.line(X,H-y,W-X,H-y)


def wrap(s,maxwidth,font="Text",size=10.5):
    lines=[]
    row=""
    tokens=re.findall(r"[a-zA-Z0-9]+(?:[./-][a-zA-Z0-9]+)*|.",s)
    for word in tokens:
        candidate=row+word
        if width(candidate,font,size)>maxwidth:
            if word in "，。！？、；：）】”,.?!)]" or row.endswith(("“","（","【","(")):
                saved=row[-1]
                row=row[:-1]
                if saved.isascii() and saved.isalnum():
                    previous=re.search("[A-Za-z0-9]+$",row)
                    if previous:
                        saved=previous[0]+saved
                        row=row[:previous.start()]
                word=saved+word
            lines.append(row.rstrip())
            row=word.lstrip()
        else:
            row=candidate
    if row:
        lines.append(row.rstrip())
    assert all(x and width(x,font,size)<=maxwidth+1 for x in lines),lines
    return lines


def url_link(x,y,label,href):
    text(x,y,label,8,BLUE,"Latin")
    c.linkURL(href,(x,H-y-3,x+width(label,"Latin",8),H-y+9),relative=0,thickness=0)


def page(number,topic,title,summary,image,caption,steps):
    key="p"+str(number)
    english=topic=="QUICK START"
    c.bookmarkPage(key)
    c.addOutlineEntry(title,key,0)
    c.drawImage(str(logo),X,H-39,41,10,mask="auto",preserveAspectRatio=True)
    text(X+49,38,"FishToxicology",10,INK,"Bold")
    text(W-X,38,topic,8.1,BLUE,"Bold",True)
    line(53)
    text(X,91,title,23,INK,"Bold" if english else "Text")
    text(X,116,summary,10.1,MUTED)
    path=SOURCE/(image+".png")
    assert path.name in RECORD["screenshots"]
    picture=ImageReader(str(path))
    w,h=picture.getSize()
    step_x=X+105
    size=10.6 if not english else 10.2
    leading=16.2 if not english else 14.7
    rows=[(name,wrap(body,W-X-step_x,size=size)) for name,body in steps]
    row_heights=[max(2,len(body))*leading+22 for _,body in rows]
    end=698 if number==9 else 759
    hero=min(344,WIDTH*h/w,end-sum(row_heights)-178)
    assert hero>192,(title,hero,row_heights)
    draw_width=hero*w/h
    x=(W-draw_width)/2
    y=138+hero
    c.drawImage(picture,x,H-y,draw_width,hero,preserveAspectRatio=True)
    c.setLineWidth(.5)
    c.setStrokeColor(HexColor(LIGHT))
    c.rect(x,H-y,draw_width,hero)
    text(X,y+18,caption,8.7,MUTED)
    start=y+39
    space=min(13,(end-start-sum(row_heights))/len(rows))
    assert space>=-1,(title,space)
    for n,((name,body),row_height) in enumerate(zip(rows,row_heights),1):
        line(start)
        baseline=start+20+space*.45
        text(X,baseline,str(n).zfill(2),8.5,BLUE,"Bold")
        text(X+23,baseline,name,11.4 if not english else 9.6,INK,"Text" if not english else "Bold")
        for index,s in enumerate(body):
            text(step_x,baseline+index*leading,s,size)
        start+=row_height+space
    assert start<=end+1
    if number==9:
        line(701)
        text(X,723,"FishToxicology-Setup-"+VERSION+"-x64.exe   /   SHA-256",9,INK,"Bold")
        text(X,743,SETUP,9.1,BLUE,"Mono")
        text(X,764,"%LOCALAPPDATA%\\Programs\\FishToxicology\\"+VERSION+"\\Uninstall.exe",8.7,INK,"Mono")
    line(785)
    text(X,804,TITLE,8,MUTED,"Latin")
    url_link(X+155,804,"GitHub Actions  /  "+RUN,URL)
    url_link(X+334,804,"Feedback",REPO+"/issues/new/choose")
    text(W-X,804,f"{number:02d}   /   {len(PAGES):02d}",8.4,INK,"Bold",True)
    c.showPage()


for number,content in enumerate(PAGES,1):
    page(number,*content)
c.save()

reader=PdfReader(OUTPUT)
assert len(PAGES)==len(reader.pages)==len(reader.outline)==10
for number,document in enumerate(reader.pages):
    body=document.extract_text()
    title=PAGES[number][1]
    assert title in body and VERSION in body and RUN in body,(number,title)
    assert len(document["/Annots"])==2
    assert "\ufffd" not in body and "\x00" not in body
    expected={URL,REPO+"/issues/new/choose"}
    assert {a.get_object()["/A"]["/URI"] for a in document["/Annots"]}==expected
    assert (SETUP in body)==(number==8)
subprocess.run(["pdftoppm","-png","-scale-to","1080",str(OUTPUT),str(PREVIEW/"page")],check=True)
renders=list(PREVIEW.glob("page-*.png"))
assert len(renders)==len(PAGES) and all(p.stat().st_size>10000 for p in renders)
proof=dict(version=VERSION,commit=BUILD,run=RUN,setup_sha256=SETUP,name=OUTPUT.name,
           sha256=hashlib.sha256(OUTPUT.read_bytes()).hexdigest(),pages=len(PAGES),
           rendered=len(renders),screenshots=[content[3]+".png" for content in PAGES],
           output_bytes=OUTPUT.stat().st_size)
(PROOF/"guide.json").write_text(json.dumps(proof,sort_keys=True)+"\n",encoding="utf-8")
print("GUIDE_PASS",json.dumps(proof))
