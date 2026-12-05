import jurialmunkey.reqapi
from tmdbhelper.lib.addon.plugin import get_setting
from tmdbhelper.lib.addon.logger import kodi_log
from tmdbhelper.lib.files.bcache import BasicCache
from tmdbhelper.lib.addon.tmdate import get_timestamp
from jurialmunkey.window import get_property


def null_function(*args, **kwargs):
    return


CONNECT_TIMEOUT = 3.05  # Seconds to open a connection. A server that does not answer in this time is down or unreachable


class RequestAPI(jurialmunkey.reqapi.RequestAPI):
    error_notification = True
    _basiccache = BasicCache

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        notification = kwargs.get('error_notification', args[4] if len(args) > 4 else None)
        self._error_notification = True if notification is None else notification

    @property
    def is_connection_error_active(self):
        """ Another thread can set the connection error while this request waits """
        self.req_connect_err = get_property(self.req_connect_err_prop, is_type=float) or 0
        return bool(get_timestamp(self.req_connect_err))

    def get_simple_api_request(self, request=None, postdata=None, headers=None, method=None):
        timeout = (CONNECT_TIMEOUT, self.timeout)
        try:
            if method == 'delete':
                return self.session.delete(request, data=postdata, headers=headers, timeout=timeout)
            if method == 'put':
                return self.session.put(request, data=postdata, headers=headers, timeout=timeout)
            if method == 'json':
                return self.session.post(request, json=postdata, headers=headers, timeout=timeout)
            if method == 'json_delete':
                return self.session.delete(request, json=postdata, headers=headers, timeout=timeout)
            if postdata or method == 'post':  # If pass postdata assume we want to post
                return self.session.post(request, data=postdata, headers=headers, timeout=timeout)
            return self.session.get(request, headers=headers, timeout=timeout)
        except self.requests.exceptions.ConnectTimeout as errt:
            # The network can need a moment after a Wi-Fi reconnect, so retry once. A second timeout counts as a timeout
            if self.is_connection_error_active:
                return  # Another request already reported the error and started the wait time
            if self.max_retries.allow_retry('connect', request, errt):
                return self.get_simple_api_request(request=request, postdata=postdata, headers=headers, method=method)
            self.max_retries.get_exceptions('connect', request, reset=True)
            self.timeout_error(errt)
        except self.requests.exceptions.Timeout as errt:
            self.timeout_error(errt)  # Check Timeout before ConnectionError: a read timeout is not a connection error
        except self.requests.exceptions.ConnectionError as errc:
            if self.is_connection_error_active:
                return  # Another request already reported the error and started the wait time
            if self.max_retries.allow_retry('connect', request, errc):
                return self.get_simple_api_request(request=request, postdata=postdata, headers=headers, method=method)
            self.connection_error(self.max_retries.get_exceptions('connect', request, reset=True), check_status=True)
        except Exception as err:
            self.kodi_log(f'RequestError: {err}', 1)

    def do_error_notification(self, log_msg, note_head, note_body, notification=True):
        return super().do_error_notification(
            log_msg, note_head, note_body,
            notification=notification and get_setting('connection_notifications'))

    @staticmethod
    def kodi_log(msg, level=0):
        kodi_log(msg, level)


class NoCacheRequestAPI(RequestAPI):
    _basiccache = null_function
