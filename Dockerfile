FROM python:3.12-slim
WORKDIR /app
RUN useradd --create-home citytrip
COPY --chown=citytrip:citytrip travel_agent ./travel_agent
COPY --chown=citytrip:citytrip static ./static
COPY --chown=citytrip:citytrip run.py ./run.py
RUN mkdir -p /app/data && chown citytrip:citytrip /app/data
USER citytrip
ENV PYTHONUNBUFFERED=1
ENV PORT=8765
EXPOSE 8765
CMD ["python", "run.py", "--host", "0.0.0.0"]
