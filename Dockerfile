# The server runs student code in a restricted child process. That limits
# accidents; the container is the boundary. Do not mount secrets into it.
FROM python:3.13-slim
RUN useradd --create-home --uid 10001 earned && mkdir /data && chown earned /data
COPY . /src
RUN pip install --no-cache-dir "/src[anthropic]" && rm -rf /src
USER earned
EXPOSE 8765
# Pass ANTHROPIC_API_KEY at run time, never at build time. Add --allow-host
# with the name students type, or their requests are refused.
ENTRYPOINT ["earned", "serve", "--host", "0.0.0.0", "--data", "/data", "--provider", "anthropic"]
