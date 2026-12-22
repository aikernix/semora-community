from __future__ import annotations

import asyncio
from asyncio import sleep as retry_sleep
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from .model_diagnostics import RequestDiagnostics, read_response, await_public_delivery, NoDeliveryTimeoutError, debug_payload,log_context,next_http_round

import json
import os
import re
from typing import Any

import httpx

from .thinking import (rejected_thinking_tool_choice, response_error_body, thinking_options,
                       unsupported_parameter)


_temperature = ContextVar("semora_model_temperature", default=0.3)


@contextmanager
def analysis_sampling():
    """Limit sampling variation during analysis without mutating the shared client."""
    token = _temperature.set(0.0)
    try:
        yield
    finally:
        _temperature.reset(token)


class ModelError(RuntimeError):
    pass


class _ContextRejected(Exception):
    """The provider explicitly refused the input size before generation."""


def input_too_large(status, detail):
    if status == 413:
        return True
    return status in (400, 422) and bool(re.search(
        r"context_length_exceeded|maximum context length|context (?:window|length) (?:exceeded|is too (?:long|large))|"
        r"(?:input|prompt|request body) (?:length |size )?(?:is too (?:long|large)|exceeds|must be (?:less than|in range))|"
        r"(?:上下文|输入内容)(?:长度)?(?:过长|超限|超过)",
        detail.decode("utf-8", errors="ignore"), re.I,
    ))


def ambiguous_rejection(status, detail):
    """Do not reinterpret authentication, quota, configuration or network failures."""
    if status not in (400, 422, 500):
        return False
    return not re.search(
        r"authenticat|unauth|forbidden|permission|access.denied|api[ _-]?key|invalid.token|"
        r"quota|billing|insufficient|rate.limit|too many requests|overload|timeout|timed.out|"
        r"model.{0,60}(?:not.found|not.exist|unavailable|unsupported|invalid|unknown)|"
        r"(?:invalid|unknown|unsupported|missing|not.supported).{0,32}(?:model|parameter|argument|tool|schema|field)|"
        r"tool.choice|response.format|validation.error|content.filter|safety|"
        r"认证|鉴权|密钥|权限|限流|余额|配额|超时|参数错误|模型不存在|不支持",
        detail.decode("utf-8", errors="ignore"), re.I,
    )


class ModelServiceError(ModelError):
    """Provider/transport failure, distinct from application configuration bugs."""


class _AmbiguousRejection(Exception):
    def __init__(self, error):
        self.original = error
        super().__init__(str(error))


class PermanentModelError(ModelServiceError):
    """The same request cannot succeed without changing configuration or input."""


def retry_delay(header, attempt):
    """Honor both Retry-After formats. Callers reject waits outside their budget."""
    import time
    from email.utils import parsedate_to_datetime

    if header:
        try:
            return max(0, float(int(header)))
        except (ValueError, OverflowError):
            try:
                return max(0, parsedate_to_datetime(header).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError, OSError):
                pass
    return 2 ** attempt


class ModelTimeoutError(ModelServiceError):
    """A model call exhausted its configured transport timeout attempts."""


class ModelRateLimitError(ModelServiceError):
    def __init__(self, retry_after: str | None):
        super().__init__('模型服务返回 HTTP 429，请等待限流窗口恢复')
        self.retry_after = retry_after








class TaskSupersededError(ModelError):
    """A stale response must not replace a newer authoritative task input."""


class NoDeliveryError(ModelError):
    public_message='模型在交付截止时间内未返回答案或工具参数，已停止本次分析；需求与已确认口径已保留。'




class PlanValidationError(ModelError):
    """Keep diagnostic details for callers, with a separate user-facing message."""
    public_message = '模型暂未能将已确认口径完整落实为可执行方案，已停止本次分析。请重新分析，详细原因可在分析记录中查看。'


class ContextLimitError(PermanentModelError):
    """The provider explicitly rejected the input length."""


class StructuredModel:
    """Compatible model client; only reasoning counts, never reasoning text, are retained."""

    def __init__(self) -> None:
        self.base_url = os.getenv("LLM_BASE_URL", "").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "")
        self.model = os.getenv("LLM_MODEL", "deepseek-chat")
        self.mode = os.getenv("LLM_MODE", "optional").lower()
        self.timeout_seconds = float(os.getenv("LLM_TIMEOUT_SECONDS", "300"))
        self.thinking_protocol = os.getenv("LLM_THINKING_PROTOCOL","auto")
        self.request_retries = max(0, min(2, int(os.getenv('LLM_REQUEST_RETRIES', '1'))))

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    @property
    def required(self) -> bool:
        return self.mode == "required"

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"

    async def complete_json(self, system: str, user: str, *, on_request_event=None) -> dict[str, Any]:
        if not self.configured:
            raise PermanentModelError("LLM 未配置")
        from .context_budget import prepare_context
        messages,_=prepare_context([{'role':'system','content':system},{'role':'user','content':user}],[],enforce=False)
        from .model_diagnostics import current_json_options
        options=current_json_options()
        body={'model':self.model,'temperature':_temperature.get(),'messages':messages}
        if not options or options[0]=='json_object':
            body['response_format']={'type':'json_object'}
        raw = await self._request(body,on_request_event)
        content = raw.get('content')
        if not isinstance(content, str):
            raise ModelError("模型未返回 JSON 文本")
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.IGNORECASE)
        try:
            value = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ModelError("模型返回的 JSON 无法解析") from exc
        if not isinstance(value, dict):
            raise ModelError("模型返回必须是 JSON 对象")
        return value

    async def complete_messages(self, messages: list[dict], tools: list[dict], **kwargs: Any) -> dict:
        """Native tool calling; do not request or forward model-private reasoning."""
        if not self.configured:
            raise ModelError('LLM 未配置')
        body = {'model': self.model, 'temperature': _temperature.get(), 'messages': messages, 'tools': tools}
        if kwargs.get('tool_choice') is not None:
            body['tool_choice'] = kwargs['tool_choice']
        if kwargs.get('parallel_tool_calls') is not None:
            body['parallel_tool_calls'] = kwargs['parallel_tool_calls']
        if kwargs.get('max_tool_argument_chars'):
            # Internal transport policy, never forwarded to provider APIs.
            body['_semora_tool_argument_limit']=kwargs['max_tool_argument_chars']
        return await self._request(body, kwargs.get('on_request_event'))

    async def _request(self, body, callback=None):
        from .timeout_policy import reserve_extra_request

        body=dict(body)
        argument_limit=body.pop('_semora_tool_argument_limit',None)
        thinking=os.getenv('LLM_ENABLE_THINKING','').strip().lower()
        from .model_diagnostics import current_json_options
        options=current_json_options()
        if options and options[1]!='inherit':
            thinking='' if options[1]=='omit' else options[1]
        try:
            thinking_fields = thinking_options(self.endpoint,self.thinking_protocol,thinking)
        except ValueError as exc:
            raise ModelError(str(exc)) from exc
        body.update(thinking_fields)
        streaming=os.getenv('LLM_STREAM_ENABLED','true').lower()=='true'
        if streaming:
            body={**body,'stream':True}
            if os.getenv('LLM_STREAM_INCLUDE_USAGE','true').lower()=='true':
                body['stream_options']={'include_usage':True}
        from .knowledge_budget import fit_knowledge_request
        from .context_budget import encoded_size

        from .token_budget import estimate, for_model, splittable
        budget = for_model(self)
        limit = budget.limit()
        tokens = await asyncio.to_thread(estimate, body)
        if tokens > limit:
            from .context_budget import prepare_context
            messages, _ = prepare_context(body["messages"], body.get("tools", []),
                                          enforce=False, compact_escapes=True)
            body = {**body, "messages": messages}
            body = await fit_knowledge_request(self, body, callback, target_tokens=limit)
            tokens = await asyncio.to_thread(estimate, body)
            if tokens > limit and splittable.get():
                raise ContextLimitError("本批证据超过可用输入预算，按完整条目分批核对")
        # Mandatory material is never sliced just to hit a soft target.
        for round_index in range(3):
            try:
                return await self._send_body(body, callback, thinking_fields, argument_limit, streaming,
                                             allow_probe=round_index == 0, estimate_tokens=tokens, budget=budget)
            except _AmbiguousRejection as rejected:
                # No model-based exclusions for a speculative fallback. Keep user facts,
                # exact codes, source identities and tool schemas intact.
                from .context_budget import prepare_context

                before = encoded_size(body)
                messages, _ = prepare_context(
                    body["messages"], body.get("tools", []), enforce=False, compact_escapes=True
                )
                smaller = await fit_knowledge_request(
                    self, {**body, "messages": messages}, target_bytes=0, dedup_only=True
                )
                after = encoded_size(smaller)
                if after >= before:
                    raise rejected.original from rejected.__cause__
                reserve_extra_request()
                if callback:
                    callback("agent.context.retry", {
                        "original_bytes": before, "request_bytes": after,
                        "summary": "大请求失败原因不明，已精简格式和重复内容，尝试补发一次",
                    })
                try:
                    return await self._send_body(smaller, callback, thinking_fields, argument_limit,
                                                 streaming, probe=True, estimate_tokens=await asyncio.to_thread(estimate, smaller), budget=budget)
                except (ModelError, _ContextRejected) as secondary:
                    raise rejected.original from secondary
            except _ContextRejected:
                budget.reject(tokens)
                if round_index == 2:
                    break
                before = encoded_size(body)
                smaller = await fit_knowledge_request(
                    self, body, callback, target_bytes=before * (65 if round_index == 0 else 40) // 100
                )
                if encoded_size(smaller) >= before:
                    break
                reserve_extra_request()
                body = smaller
                tokens = await asyncio.to_thread(estimate, body)
                if callback:
                    callback("agent.context.retry", {
                        "original_bytes": before, "request_bytes": encoded_size(body),
                        "summary": "模型拒绝过长输入，已精简知识证据并重新请求",
                    })
        raise ContextLimitError("模型输入超出服务限制，已保留必要条件与证据。请缩小查询范围或更换支持更长上下文的模型。")

    async def _send_body(self, body, callback, thinking_fields, argument_limit, streaming,
                         *, allow_probe=False, probe=False, estimate_tokens=0, budget=None):
        from .context_budget import context_limit
        from .timeout_policy import model_attempt_isolated, reserve_extra_request, task_timeouts

        policy = task_timeouts()
        timeout_seconds = policy.model_request_seconds if policy else self.timeout_seconds
        request_retries = policy.model_retries if policy else self.request_retries
        delivery_retries = policy.delivery_retries if policy else 0
        from .model_diagnostics import current_delivery_budget
        scoped_budget = current_delivery_budget()
        delivery_seconds=float(scoped_budget[0] if scoped_budget else (policy.query_delivery_seconds if policy else os.getenv('LLM_NO_DELIVERY_SECONDS','60')))
        if delivery_seconds < 0:
            raise ModelError('LLM_NO_DELIVERY_SECONDS 不能为负数')
        callback=callback or (lambda *args:None)
        metadata={'model':self.model,'message_count':len(body['messages']),'tool_count':len(body.get('tools',[])),
                  'stream_requested':streaming,'request_bytes':len(json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf-8')),
                  'request_timeout_seconds':timeout_seconds,'thinking_mode':'disabled' if thinking_fields else 'provider_default',
                  'max_tool_argument_chars':argument_limit}
        metadata['no_delivery_seconds']=delivery_seconds
        if budget is not None:
            metadata.update(estimated_input_tokens=estimate_tokens, input_budget_tokens=budget.limit())
        # Legacy byte threshold only controls the unknown-error recovery probe.
        allow_probe = (allow_probe and not model_attempt_isolated()
                       and metadata["request_bytes"] >= context_limit() // 2)
        if probe or model_attempt_isolated():
            request_retries = delivery_retries = 0
        max_attempts = 1 + max(request_retries, delivery_retries)
        for attempt in range(max_attempts):
            if attempt:
                reserve_extra_request()
            diagnostic=RequestDiagnostics({**metadata,**log_context(),'http_round':next_http_round(),'attempt':attempt+1, 'max_attempts':max_attempts},callback)
            debug_payload('model.http.request',{'request_id':diagnostic.data['diagnostic_id'],
                'http_round':diagnostic.data['http_round'],'attempt':attempt+1,'body':body},secrets=[self.api_key])
            diagnostic.emit('agent.request.started',f'正在请求模型，第 {attempt+1} 次尝试；约 {metadata["request_bytes"]} 字节')
            detail = b""
            heartbeat=asyncio.create_task(diagnostic.heartbeat())
            try:
                # The request deadline still applies when SSE keeps arriving.
                async with asyncio.timeout(timeout_seconds):
                    async def send_and_read():
                        nonlocal detail
                        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                            while True:
                                async with client.stream('POST',self.endpoint,headers={'Authorization':f'Bearer {self.api_key}'},json=body,extensions={'trace':diagnostic.transport_trace}) as response:
                                    diagnostic.headers(response)
                                    if response.status_code == 500 and allow_probe and attempt >= request_retries:
                                        detail = await response_error_body(response)
                                    if response.status_code in {400,413,422}:
                                        detail = b"" if response.status_code == 413 else await response_error_body(response)
                                        if input_too_large(response.status_code, detail):
                                            raise _ContextRejected()
                                        if rejected_thinking_tool_choice(detail):
                                            raise PermanentModelError('模型当前的思考模式不支持流程所需的强制工具调用。请关闭思考或选择支持该能力的模型。')
                                        field = next(iter(thinking_fields),None)
                                        if not probe and field and unsupported_parameter(field,detail):
                                            body.pop(field)
                                            thinking_fields.clear()
                                            metadata['thinking_mode'] = 'provider_default'
                                            diagnostic.data['thinking_mode'] = 'provider_default'
                                            diagnostic.emit('agent.request.thinking_fallback','模型不支持思考参数，改用服务默认值并重试一次')
                                            reserve_extra_request()
                                            continue
                                    response.raise_for_status()
                                    return await read_response(response,diagnostic)
                    result=await await_public_delivery(send_and_read(),diagnostic,delivery_seconds)
                if budget is not None:
                    budget.observe(estimate_tokens, diagnostic.data.get("prompt_tokens"))
                diagnostic.data['stage']='completed'
                debug_payload('model.http.response',{'request_id':diagnostic.data['diagnostic_id'],
                    'http_round':diagnostic.data['http_round'],'duration_ms':diagnostic.elapsed(),'body':result},secrets=[self.api_key])
                diagnostic.emit('agent.request.completed',f'模型请求完成：总耗时 {diagnostic.elapsed()/1000:.1f} 秒；首个响应事件 {diagnostic.data.get("first_event_ms", "未知")} ms；推理字符 {diagnostic.data["reasoning_chars"]}，输出字符 {diagnostic.data["output_chars"]}，工具参数字符 {diagnostic.data["tool_argument_chars"]}；推理token {diagnostic.data.get("reasoning_tokens", "服务未返回")}，输出token {diagnostic.data.get("completion_tokens", "服务未返回")}')
                return result
            except NoDeliveryTimeoutError as exc:
                diagnostic.data['timeout_kind']='no_delivery_deadline'
                retries_remaining = max(0, delivery_retries - attempt)
                diagnostic.data.update(retryable=bool(retries_remaining), retries_remaining=retries_remaining,
                                       timeout_seconds=delivery_seconds)
                diagnostic.emit('agent.request.timeout',f'模型 {delivery_seconds:g} 秒未交付答案或工具参数；部分产物不执行')
                if retries_remaining:
                    diagnostic.emit('agent.request.retry',f'等待模型交付超时，1 秒后执行第 {attempt + 2} 次请求')
                    await retry_sleep(1)
                    continue
                raise NoDeliveryError(scoped_budget[1] if scoped_budget else NoDeliveryError.public_message) from exc
            except (httpx.ReadTimeout,TimeoutError) as exc:
                diagnostic.data['timeout_kind']='read_idle' if isinstance(exc,httpx.ReadTimeout) else 'request_deadline'
                diagnostic.data.update(retries_remaining=max(0, request_retries - attempt),
                                       retryable=attempt < request_retries, timeout_seconds=timeout_seconds)
                diagnostic.emit('agent.request.timeout',f'模型请求达到 {timeout_seconds:g} 秒等待限制；已保留响应进度')
                if attempt<request_retries:
                    diagnostic.data['next_attempt']=attempt+2
                    diagnostic.emit('agent.request.retry',f'模型请求超时，正在进行第 {attempt+1}/{request_retries} 次重试；部分输出不执行')
                    if policy is not None:
                        await retry_sleep(1)
                    continue
                raise ModelTimeoutError(f'模型响应读取超时（ReadTimeout）：单次等待上限 {timeout_seconds:g} 秒，已重试 {attempt} 次；请查看请求阶段及响应进度') from exc
            except asyncio.CancelledError:
                diagnostic.emit('agent.request.cancelled','请求被上层取消（可能是Agent总时限或用户停止），已保留响应进度')
                raise
            except (httpx.HTTPStatusError, httpx.RequestError, KeyError, IndexError, TypeError, ValueError) as exc:
                response = exc.response if isinstance(exc, httpx.HTTPStatusError) else None
                status = response.status_code if response is not None else None
                header = response.headers.get("Retry-After") if response is not None else None
                # Relationship analysis owns its 429 delay outside the concurrency slot.
                temporary = status in {408, 500, 502, 503, 504} or (status == 429 and not scoped_budget)
                temporary |= isinstance(exc, (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError,
                                               KeyError, IndexError, TypeError, ValueError))
                delay = retry_delay(header, attempt)
                if temporary and attempt < request_retries and delay <= timeout_seconds:
                    diagnostic.data.update(retryable=True, delay_seconds=delay, retries_remaining=request_retries-attempt)
                    diagnostic.emit("agent.request.retry", f"模型请求暂不可用，{delay:g} 秒后重试当前请求")
                    await retry_sleep(delay)
                    continue
                if status is not None:
                    error = ModelServiceError if temporary else PermanentModelError
                    failure = error(f"模型服务返回 HTTP {status}，请检查服务状态、认证、额度和接口参数")
                    if allow_probe and ambiguous_rejection(status, detail):
                        raise _AmbiguousRejection(failure) from exc
                    diagnostic.emit("agent.request.failed", f"模型服务返回 HTTP {status}")
                    if status == 429:
                        raise ModelRateLimitError(header) from exc
                    raise failure from exc
                if isinstance(exc, httpx.RequestError):
                    diagnostic.data["error_type"] = type(exc).__name__
                    diagnostic.emit("agent.request.failed", "模型网络请求失败")
                    raise ModelServiceError("模型网络连接暂不可用，请检查服务地址和网络") from exc
                diagnostic.emit("agent.request.failed", "模型响应格式无效或流未完整结束，部分输出不执行")
                raise ModelError(f"模型响应格式无效（{type(exc).__name__}），未取得有效的消息结构") from exc
            finally:
                if diagnostic.data['stage']!='completed':
                    debug_payload('model.http.incomplete',{'request_id':diagnostic.data['diagnostic_id'],
                        'http_round':diagnostic.data['http_round'],'diagnostics':diagnostic.data})
                heartbeat.cancel()
                with suppress(asyncio.CancelledError):await heartbeat


structured_model = StructuredModel()
