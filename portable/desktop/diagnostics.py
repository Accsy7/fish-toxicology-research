"""Bounded, stable error codes. Raw exceptions never go in shareable receipts."""
import errno
import gzip
import zlib
import http.client
import socket
import sqlite3
import ssl
import urllib.error
import zipfile

# title, action, whether an unassisted network retry is appropriate
MESSAGES = {
    "handoff": ("交接清单与备份不匹配", "请选择这次完整备份对应的交接清单，或改用导出时单独保存的 SHA-256。", False),
    "backup_pair": ("管理备份缺件或配套说明不匹配", "请选择同时保留同名 .sqlite 和 .json 的备份。请勿改名、混用或手动补写摘要。", False),
    "backup_limit": ("管理备份超过恢复上限", "单份管理备份的恢复上限为 16 GiB。请保留当前管理目录和历史备份。", False),
    "backup_changed": ("备份在预览后发生变化", "请重新选择原始 ZIP 并核对恢复范围。原有资料和版本已保留。", False),
    "archive_format": ("不能恢复此资料库归档", "请使用正式资料库「导出当前库」生成的完整 ZIP。示例、文件选集和个人文档备份需分开处理。", False),
    "document": ("无法处理个人文档", "请核对原件类型、大小和完整性，或重新选择有效备份。已有资料会保留。", False),
    "model": ("本机语义检索不可用", "核对本机模型服务和索引。关键词检索仍可用。", False),
    "permission": ("没有读取或写入权限", "确认该文件夹可用，或改选本人可写的本机目录。", False),
    "dns": ("无法解析来源地址", "请检查网络连接与 DNS 设置。网络恢复后可以继续，不会重下已核对的数据块。", True),
    "proxy_auth": ("代理服务器要求登录", "请先在系统或单位提供的代理客户端中完成身份验证，再继续任务。请勿在反馈中附上账号或密码。", False),
    "proxy": ("无法连接代理服务器", "请核对系统代理地址和端口，确认代理服务可用后再继续。", False),
    "portal": ("当前网络需要登录", "请先在系统浏览器中完成网络登录，再继续任务。", False),
    "redirect": ("来源要求转到其他地址", "已停止下载。请重新核对发布清单与来源地址，保留已有断点。", False),
    "network_access": ("来源拒绝访问", "确认该版本允许下载。有获准原件时请使用本地导入。", False),
    "not_found": ("来源已移除该版本", "核对发布清单。换版前先保留现有文件。", False),
    "rate_limited": ("来源限制请求频率", "软件会按来源的等待时间重试。长时间限流可稍后继续。", True),
    "temporarily_unavailable": ("来源暂时不可用", "稍后继续，已核对的文件和断点会保留。", True),
    "network_timeout": ("连接或读取超时", "检查网络后继续。已确认的数据块无需重下。", True),
    "disconnected": ("传输中断", "检查网络后继续。未完成的数据块将重新取得。", True),
    "tls": ("无法验证安全连接", "核对系统时间和官方地址，保持证书校验开启。", False),
    "source_changed": ("来源版本已改变", "原版本与断点已保留。请重新核对清单并另建版本。", False),
    "source_invalid": ("来源不符合下载清单", "核对文件名、登记地址、长度与摘要。", False),
    "response_invalid": ("来源返回的内容不完整或范围异常", "已保留核验通过的断点。请稍后继续，若反复出现请核对来源清单。", False),
    "range": ("来源不接受分块续传", "已有断点不会被覆盖。请从同版可续传的来源继续。", False),
    "hash_mismatch": ("文件校验不通过", "保留原件，核对同一版本的完整归档后重试。", False),
    "space": ("可用空间不足", "腾出足够空间或选择其他资料盘，再继续任务。", False),
    "busy": ("文件正被使用", "先退出占用该资料库的程序，再重试。", False),
    "missing": ("缺少所需原件或清单", "确认资料盘已经接入，必要时重新选定原资料位置。", False),
    "unsafe_path": ("无法确认目录归属", "请选择本机原始目录，避开软链接、联接、网络盘和盘符根目录。", False),
    "version_conflict": ("当前版本已改变", "刷新后重新选择。当前接入与旧版本均已保留。", False),
    "locked": ("资料库正在处理其他任务", "等当前任务结束或停止后再继续。", False),
    "damaged_state": ("管理数据库未通过检查", "保留现有资料和管理文件，使用最近一次备份恢复。", False),
    "data_schema": ("来源字段或格式发生变化", "核对发布说明和数据版本。请保留原件，在读取器支持该格式后再建库。", False),
    "memory": ("可用内存不足", "关闭占用内存较多的程序，再继续任务。已经接入的版本会保留。", False),
    "no_probe": ("没有可抽查的记录", "确认当前版本的收录范围。已核对文件的结果会保留。", False),
    "lookup_mismatch": ("查询与抽样记录不一致", "核对来源版本和索引，再单独复查这个组件。", False),
    "bad_index": ("索引无法回读", "用已核对的原件建立新索引，原索引会保留。", False),
    "no_library": ("尚未接入资料库", "请选择带有原资料的文件夹，或创建空资料库。", False),
    "unsupported": ("此来源暂不支持自动恢复", "请使用本人获准的原件和对应版本清单。", False),
    "export": ("导出内容未通过回读", "请重新查询后再导出，检查标识、版本和结果行数。", False),
    "invalid_request": ("输入无效", "检查查询内容、选择的组件和文件格式。", False),
    "cancelled": ("已停止", "已保存完成的步骤。可从任务记录继续。", False),
    "interrupted": ("程序在完成前退出", "可从任务记录继续。接续前会重新核对原版本和已落盘数据。", False),
    "internal": ("操作未能完成", "请保留本机任务记录，按错误代码和失败步骤排查。", False),
}


class Fault(Exception):
    def __init__(self, code, detail="", *, retry_after=None):
        self.code = code if code in MESSAGES else "internal"
        raw = str(detail)
        self.detail = raw if len(raw)<=800 else raw[:160]+" … "+raw[-620:]
        self.retry_after = retry_after
        self.retryable = MESSAGES[self.code][2]
        super().__init__(MESSAGES[self.code][0])

    def public(self, local=False):
        title, action, _ = MESSAGES[self.code]
        result = dict(code=self.code, title=title, action=action, retryable=self.retryable)
        if local and self.detail:
            result["detail"] = self.detail
        if self.retry_after is not None:
            result["retry_after_seconds"] = int(self.retry_after)
        return result


def http_error(status, retry_after=None):
    if status in (401,403):
        code = "network_access"
    elif status == 407:
        code = "proxy_auth"
    elif status == 511:
        code = "portal"
    elif status in (301,302,303,307,308):
        code = "redirect"
    elif status in (404,410):
        code = "not_found"
    elif status == 429:
        code = "rate_limited"
    elif status in (408,500,502,503,504):
        code = "temporarily_unavailable"
    elif status in (412,416):
        code = "source_changed"
    else:
        code = "source_invalid"
    return Fault(code,"HTTP "+str(status),retry_after=retry_after)


def classify(exc):
    if isinstance(exc,Fault):
        return exc
    if isinstance(exc,urllib.error.HTTPError):
        retry=exc.headers.get("Retry-After","") if exc.headers else ""
        return http_error(exc.code,int(retry) if retry.isdigit() and len(retry)<10 else None)
    if isinstance(exc,urllib.error.URLError):
        return classify(exc.reason) if isinstance(exc.reason,Exception) else Fault("disconnected")
    if isinstance(exc,ssl.SSLError):
        return Fault("tls")
    if isinstance(exc,(TimeoutError,socket.timeout)):
        return Fault("network_timeout")
    if isinstance(exc,(gzip.BadGzipFile,zipfile.BadZipFile,zlib.error)):
        return Fault("hash_mismatch","压缩文件损坏或格式不匹配。")
    if isinstance(exc,MemoryError):
        return Fault("memory")
    if isinstance(exc,socket.gaierror):
        return Fault("dns")
    if isinstance(exc,(ConnectionError,EOFError,http.client.IncompleteRead)):
        return Fault("disconnected")
    if getattr(exc,"errno",None) in (errno.ENOSPC,getattr(errno,"EDQUOT",-1)) or getattr(exc,"winerror",None)==112:
        return Fault("space")
    if getattr(exc,"winerror",None) in (32,33):
        return Fault("busy")
    if isinstance(exc,FileNotFoundError):
        return Fault("missing")
    if isinstance(exc,PermissionError):
        return Fault("permission")
    if isinstance(exc,sqlite3.DatabaseError):
        # Primary result codes are shared by their extended variants (e.g. BUSY_SNAPSHOT).
        code=(getattr(exc,"sqlite_errorcode",0) or 0) & 0xff
        if code in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
            return Fault("busy")
        if code==sqlite3.SQLITE_FULL:
            return Fault("space")
        if code in (sqlite3.SQLITE_READONLY,sqlite3.SQLITE_PERM):
            return Fault("permission")
        if code==sqlite3.SQLITE_NOMEM:
            return Fault("memory")
        return Fault("damaged_state")
    if isinstance(exc,(ValueError,RuntimeError,OSError)):
        message=str(exc)
        for words, code in [(("空间不足","磁盘空间","工作空间","磁盘运行余量","No space left","disk full"),"space"),
                           (("Out of Memory","OutOfMemory","内存不足"),"memory"),
                           (("表头","字段","格式不符","字段变化","GAF requires","Missing column","Invalid Input Error"),"data_schema"),
                           (("MD5","摘要不","校验失败","校验未通过"),"hash_mismatch"),
                           (("版本已","清单变化","版本发生","期间更新","期间 PubChem 正在更新","原料发生变化"),"source_changed"),
                           (("索引","分桶"),"bad_index")]:
            if any(word in message for word in words):
                return Fault(code, message)
        return Fault("invalid_request" if isinstance(exc,ValueError) else "internal",message)
    return Fault("internal",type(exc).__name__)
