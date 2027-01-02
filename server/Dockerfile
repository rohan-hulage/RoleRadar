# RoleRadar for a computer without a screen, such as a small Linux server. It works on ARM and on Intel or AMD.
# Build it from the folder with the files of a release: docker build -f Dockerfile -t roleradar .
FROM python:3.13-slim-trixie

# Chrome for the forms, a screen that exists only in memory (Xvnc), and the page that shows that screen (noVNC).
RUN set -eu; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl gpg; \
    curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg; \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" \
      > /etc/apt/sources.list.d/google-chrome.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends google-chrome-stable tigervnc-standalone-server novnc fonts-noto-core tini; \
    apt-get purge -y gpg; \
    apt-get autoremove -y; \
    rm -rf /var/lib/apt/lists/*

# The exact library versions that the release was tested with.
COPY libraries.txt roleradar-*.whl /tmp/app/
RUN pip install --no-cache-dir --no-deps -r /tmp/app/libraries.txt \
    && pip install --no-cache-dir --no-deps /tmp/app/roleradar-*.whl \
    && rm -r /tmp/app

# The app has no administrator rights. Everything it keeps is in /data.
RUN useradd --uid 10001 --create-home app && mkdir /data && chown app /data && chmod 700 /data
USER app
VOLUME /data
ENV ROLERADAR_DATA_DIR=/data ROLERADAR_HOST=0.0.0.0 PYTHONUNBUFFERED=1
EXPOSE 8000
ENTRYPOINT ["tini", "--"]
CMD ["roleradar", "serve"]
