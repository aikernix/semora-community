"""Resolve provider-specific Chat Completions thinking parameters."""
import json
import re
from urllib.parse import urlsplit

PROTOCOLS = {'auto','deepseek','dashscope','omit'}


def thinking_protocol(endpoint, configured='auto'):
    if configured not in PROTOCOLS:
        raise ValueError('未知的思考参数格式')
    if configured!='auto':
        return configured
    host = (urlsplit(endpoint).hostname or '').lower().rstrip('.')
    if host=='api.deepseek.com':
        return 'deepseek'
    if host in {'dashscope.aliyuncs.com','dashscope-intl.aliyuncs.com','dashscope-us.aliyuncs.com'} or host.endswith('.maas.aliyuncs.com'):
        return 'dashscope'
    return 'omit'


def thinking_options(endpoint, configured, mode):
    if mode not in {'','true','false'}:
        raise ValueError('LLM_ENABLE_THINKING 必须为空、true 或 false')
    protocol = thinking_protocol(endpoint,configured)
    if mode!='false' or protocol=='omit':
        return {}
    if protocol=='deepseek':
        return {'thinking':{'type':'disabled'}}
    return {'enable_thinking':False}


def error_details(content):
    try:
        error = json.loads(content)
    except (ValueError,UnicodeError):
        return '', ''
    if not isinstance(error,dict):
        return '', ''
    error = error.get('error', error)
    if not isinstance(error,dict):
        return '', ''
    param = error.get('param')
    message = error.get('message',error.get('detail'))
    return str(param or '').lower(),str(message or '').lower()


def unsupported_parameter(field, content):
    param, message = error_details(content)
    if 'tool_choice' in message or 'tool choice' in message:
        return False
    field_pattern = rf'(?<![\w]){re.escape(field)}(?![\w])'
    names_field = param==field or re.search(field_pattern,message)
    return bool(names_field and re.search(
        r'unknown (?:field|parameter|argument)|unrecognized|unexpected (?:field|parameter|argument)|'
        r'unsupported (?:field|parameter|argument)|extra inputs? (?:are )?not permitted|'
        r'(?:field|parameter|argument)[^.;]{0,90}not supported|does not support (?:the )?(?:field|parameter|argument)',
        message))


def rejected_thinking_tool_choice(content):
    _,message = error_details(content)
    return 'thinking' in message and ('tool_choice' in message or 'tool choice' in message) and (
        'not support' in message or 'unsupported' in message)


async def response_error_body(response):
    content = bytearray()
    async for chunk in response.aiter_bytes(chunk_size=1024):
        content.extend(chunk)
        if len(content)>4096:
            return b''
    return bytes(content)
