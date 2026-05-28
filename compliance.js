function formPayload(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function attachComplianceForm(selector, endpoint) {
  const form = document.querySelector(selector);
  if (!form) return;
  const status = form.querySelector("[data-form-status]");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.textContent = "Submitting...";
    try {
      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(formPayload(form)),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Submission failed");
      status.textContent = `Logged as request #${payload.request.id}. Status: ${payload.request.status}.`;
      form.reset();
    } catch (error) {
      status.textContent = `${error.message}. Start the local server to persist this request.`;
    }
  });
}

attachComplianceForm("#correctionForm", "/api/corrections");
attachComplianceForm("#grievanceForm", "/api/grievances");
