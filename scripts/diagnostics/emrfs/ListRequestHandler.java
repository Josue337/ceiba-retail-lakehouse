package ceiba.diagnostics.emrfs;

import com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws.AmazonServiceException;
import com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws.Request;
import com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws.Response;
import com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws.handlers.RequestHandler2;
import com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws.services.s3.model.ListObjectsRequest;
import com.amazon.ws.emr.hadoop.fs.shaded.com.amazonaws.services.s3.model.ListObjectsV2Request;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;

/** Observes diagnostic list requests through the SDK used by EMRFS. */
public final class ListRequestHandler extends RequestHandler2 {
    private static final Logger LOG = LogManager.getLogger("ceiba.diagnostics.emrfs.requests");
    private static final String ROOT = "artifacts/diagnostics/emrfs";
    private static final String BRONZE = ROOT + "/bronze/incremental";
    private static final String LOT = BRONZE + "/lote=0[12]";
    private static final String RUNS = LOT + "/runs";
    private static final String RUN = RUNS + "/[a-f0-9]{32}";
    private static final String TABLE = RUN + "/fuente=(?:cliente|factura|detalle_factura|pago_factura)";
    private static final String TEMP = ROOT + "/artifacts/temp";
    private static final String UUID = "[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}";
    private static final String COMMIT_TEMP =
        "/(?:_temporary|\\.spark-staging-" + UUID + ")(?:/(?:[0-9]+|_temporary|attempt_[0-9_mr]+))*";
    // Enumerate the synthetic tree and its parents. Unexpected prefixes stay redacted.
    private static final Pattern PREFIX = Pattern.compile(
        "(?:/|(?:" + String.join("|", "artifacts", "artifacts/diagnostics", ROOT, ROOT + "/bronze",
            BRONZE, LOT, RUNS, RUN, TABLE, TABLE + "/_SUCCESS",
            RUN + COMMIT_TEMP, TABLE + COMMIT_TEMP,
            ROOT + "/artifacts", TEMP, TEMP + "/bronze-incremental"
        ) + ")(?:/|_\\$folder\\$)?)"
    );
    private static final Pattern DELIMITER = Pattern.compile("[/|:._~\\-]?");
    private static final Pattern MAX_KEYS = Pattern.compile("[0-9]{0,4}");
    private static final Pattern REQUEST_ID = Pattern.compile("[A-Z0-9]{16}");
    private static final Pattern ERROR_CODE = Pattern.compile(
        "AccessDenied|AllAccessDisabled|InvalidArgument|NoSuchBucket|SlowDown|InternalError|ServiceUnavailable"
    );

    public ListRequestHandler() {
        LOG.info("emrfs_handler_initialized");
    }

    @Override
    public void beforeRequest(Request<?> request) {
        observe(request, null);
    }

    @Override
    public void afterError(Request<?> request, Response<?> response, Exception error) {
        observe(request, error);
    }

    private static void observe(Request<?> request, Exception error) {
        try {
            Object original = request.getOriginalRequest();
            String operation;
            if (original instanceof ListObjectsV2Request) {
                operation = "ListObjectsV2";
            } else if (original instanceof ListObjectsRequest) {
                operation = "ListObjects";
            } else {
                return;
            }

            Map<String, List<String>> query = request.getParameters();
            String status = "absent";
            String errorCode = error == null ? "absent" : "unavailable";
            String requestId = "absent";
            if (error instanceof AmazonServiceException serviceError) {
                status = Integer.toString(serviceError.getStatusCode());
                errorCode = safeValue(serviceError.getErrorCode(), ERROR_CODE);
                requestId = safeValue(serviceError.getRequestId(), REQUEST_ID);
            }

            LOG.info("emrfs_list phase={} operation={} prefix={} delimiter={} max_keys={}"
                + " status={} error_code={} request_id={}", error == null ? "request" : "error",
                operation, field(query, "prefix", PREFIX), field(query, "delimiter", DELIMITER),
                field(query, "max-keys", MAX_KEYS), status, errorCode, requestId);
        } catch (RuntimeException ignored) {
            // Diagnostic code must never replace the original S3 failure.
            LOG.warn("emrfs_list_capture_unavailable");
        }
    }

    private static String field(Map<String, List<String>> query, String key, Pattern allowed) {
        if (!query.containsKey(key)) {
            return "absent";
        }
        List<String> values = query.get(key);
        if (values == null || values.isEmpty()) {
            return "present_without_value";
        }
        return values.size() == 1 ? safeValue(values.get(0), allowed) : "[redacted]";
    }

    private static String safeValue(String value, Pattern allowed) {
        if (value == null) {
            return "unavailable";
        }
        if (value.isEmpty()) {
            return "empty";
        }
        return allowed.matcher(value).matches() ? value : "[redacted]";
    }
}
