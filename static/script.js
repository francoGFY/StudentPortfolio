const menuToggle = document.querySelector(".menu-toggle");
const navLinks = document.querySelector(".nav-links");
const navItems = document.querySelectorAll(".nav-link");
const contactForm = document.querySelector("#contact-form");
const formNote = document.querySelector("#form-note");
const year = document.querySelector("#year");

if (year) {
  year.textContent = new Date().getFullYear();
}

if (menuToggle && navLinks) {
  menuToggle.addEventListener("click", () => {
    const isOpen = menuToggle.getAttribute("aria-expanded") === "true";
    menuToggle.setAttribute("aria-expanded", String(!isOpen));
    menuToggle.setAttribute("aria-label", isOpen ? "Open navigation menu" : "Close navigation menu");
    navLinks.classList.toggle("is-open", !isOpen);
  });

  navItems.forEach((item) => {
    item.addEventListener("click", () => {
      menuToggle.setAttribute("aria-expanded", "false");
      menuToggle.setAttribute("aria-label", "Open navigation menu");
      navLinks.classList.remove("is-open");
    });
  });
}

const adminAuthForm = document.querySelector("#admin-auth-form");
const adminTitle = document.querySelector("#admin-title");
const adminDescription = document.querySelector("#admin-description");
const adminUsername = document.querySelector("#admin-username");
const adminPassword = document.querySelector("#admin-password");
const adminSubmit = document.querySelector("#admin-submit");
const adminStatus = document.querySelector("#admin-status");
const adminSession = document.querySelector("#admin-session");
const adminSignout = document.querySelector("#admin-signout");

function showAdminSession() {
  if (adminAuthForm) {
    adminAuthForm.hidden = true;
  }
  if (adminSession) {
    adminSession.hidden = false;
  }
  if (adminTitle) {
    adminTitle.textContent = "You’re signed in";
  }
  if (adminDescription) {
    adminDescription.textContent = "Your account is ready to manage featured projects.";
  }
  if (adminStatus) {
    adminStatus.textContent = "";
  }
}

if (adminAuthForm && adminStatus) {
  fetch("/api/admin/status", { cache: "no-store" })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`Could not check admin status (HTTP ${response.status}).`);
      }
      return response.json();
    })
    .then((status) => {
      if (status.authenticated) {
        showAdminSession();
      }
    })
    .catch((error) => {
      adminAuthForm.hidden = true;
      adminStatus.textContent = `${error.message} Make sure the portfolio server is running.`;
    });

  adminAuthForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!adminAuthForm.reportValidity()) {
      return;
    }

    adminSubmit.disabled = true;
    adminStatus.textContent = "Signing in…";
    try {
      const response = await fetch("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          username: adminUsername.value,
          password: adminPassword.value,
        }),
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || `Login failed (HTTP ${response.status}).`);
      }
      window.location.assign("/project.html");
    } catch (error) {
      adminStatus.textContent = error.message;
    } finally {
      adminSubmit.disabled = false;
    }
  });
}

async function signOutAdmin() {
  const response = await fetch("/api/admin/logout", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: "{}",
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(result.error || `Sign out failed (HTTP ${response.status}).`);
  }
}

if (adminSignout) {
  adminSignout.addEventListener("click", async () => {
    adminSignout.disabled = true;
    adminStatus.textContent = "Signing out…";
    try {
      await signOutAdmin();
      window.location.reload();
    } catch (error) {
      adminStatus.textContent = error.message;
      adminSignout.disabled = false;
    }
  });
}

if (contactForm && formNote) {
  contactForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!contactForm.reportValidity()) {
      return;
    }

    const formData = new FormData(contactForm);
    const subject = `Portfolio message from ${formData.get("name")}`;
    const body = [
      `Name: ${formData.get("name")}`,
      `Email: ${formData.get("email")}`,
      "",
      formData.get("message"),
    ].join("\n");
    const mailto = `mailto:franco.loic.riodique@gmail.com?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;

    formNote.textContent = "Your email app should open with a draft. Review it and press Send to complete your message.";
    window.location.href = mailto;
  });
}

const projectGallery = document.querySelector("#project-gallery");
const projectUploadForm = document.querySelector("#project-upload-form");
const projectUploadStatus = document.querySelector("#project-upload-status");
const projectUploadPanel = document.querySelector("#project-upload-panel");
const projectAdminNotice = document.querySelector("#project-admin-notice");
const projectAdminLogout = document.querySelector("#project-admin-logout");

if (projectUploadPanel && projectAdminNotice) {
  fetch("/api/admin/status", { cache: "no-store" })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`Could not check admin status (HTTP ${response.status}).`);
      }
      return response.json();
    })
    .then((status) => {
      projectUploadPanel.hidden = !status.authenticated;
      projectAdminNotice.hidden = status.authenticated;
      if (status.authenticated) {
        projectAdminNotice.textContent = "";
      }
    })
    .catch((error) => {
      projectAdminNotice.textContent = `${error.message} Refresh the page to try again.`;
    });
}

if (projectAdminLogout && projectUploadPanel && projectAdminNotice) {
  projectAdminLogout.addEventListener("click", async () => {
    projectAdminLogout.disabled = true;
    if (projectUploadStatus) {
      projectUploadStatus.textContent = "Signing out…";
    }
    try {
      await signOutAdmin();
      projectUploadPanel.hidden = true;
      projectAdminNotice.hidden = false;
      projectAdminNotice.textContent = "You have signed out. Sign in again to upload projects.";
    } catch (error) {
      if (projectUploadStatus) {
        projectUploadStatus.textContent = error.message;
      }
      projectAdminLogout.disabled = false;
    }
  });
}

function createFeaturedProject(project) {
  const projectIdPattern = /^[a-f0-9]{32}$/;
  const filePathPattern = /^\/uploads\/[a-f0-9]{32}\.(?:pdf|zip|jpe?g|png|gif|webp)$/;
  if (
    !project ||
    typeof project.id !== "string" ||
    !projectIdPattern.test(project.id) ||
    typeof project.title !== "string" ||
    typeof project.description !== "string" ||
    typeof project.file !== "string" ||
    typeof project.fileName !== "string" ||
    typeof project.fileType !== "string" ||
    !filePathPattern.test(project.file)
  ) {
    throw new Error("Saved project data is invalid.");
  }

  const card = document.createElement("article");
  card.className = "project-tile featured-project-tile";
  card.dataset.projectId = project.id;

  const isImageFile = /\.(?:jpe?g|png|gif|webp)$/i.test(project.file);
  if (isImageFile) {
    const image = document.createElement("img");
    image.className = "featured-project-image";
    image.src = project.file;
    image.alt = project.title;
    image.loading = "lazy";
    card.append(image);
  } else {
    const filePreview = document.createElement("div");
    filePreview.className = "project-file-preview";
    filePreview.setAttribute("aria-hidden", "true");
    const fileType = document.createElement("span");
    fileType.textContent = project.fileType;
    filePreview.append(fileType);
    card.append(filePreview);
  }

  const body = document.createElement("div");
  body.className = "project-tile-body";

  const title = document.createElement("h2");
  title.textContent = project.title;
  body.append(title);

  const description = document.createElement("p");
  description.textContent = project.description;
  body.append(description);

  if (!isImageFile) {
    const download = document.createElement("a");
    download.className = "project-download";
    download.href = project.file;
    download.download = project.fileName;
    download.textContent = `Download ${project.fileName}`;
    body.append(download);
  }

  card.append(body);
  return card;
}

function addFeaturedProject(project) {
  const card = createFeaturedProject(project);
  const existingProject = projectGallery.querySelector(
    `[data-project-id="${project.id}"]`,
  );
  if (!existingProject) {
    projectGallery.prepend(card);
  }
}

async function loadFeaturedProjects() {
  if (!projectGallery) {
    return;
  }

  try {
    const response = await fetch("/api/projects", { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`Could not load saved projects (HTTP ${response.status}).`);
    }

    const projects = await response.json();
    if (!Array.isArray(projects)) {
      throw new Error("Saved project data is not a list.");
    }

    projects.slice().reverse().forEach(addFeaturedProject);
  } catch (error) {
    console.error("Could not load featured projects.", error);
    if (projectUploadStatus) {
      projectUploadStatus.textContent = `Could not load saved projects: ${error.message}`;
    }
  }
}

if (projectGallery) {
  loadFeaturedProjects();
}

if (projectUploadForm && projectUploadStatus) {
  projectUploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!projectUploadForm.reportValidity()) {
      return;
    }

    const submitButton = projectUploadForm.querySelector('button[type="submit"]');
    const formData = new FormData(projectUploadForm);

    submitButton.disabled = true;
    projectUploadStatus.textContent = "Uploading your project…";

    try {
      const response = await fetch("/api/projects", {
        method: "POST",
        headers: {
          Accept: "application/json",
        },
        body: formData,
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || `Upload failed (HTTP ${response.status}).`);
      }

      addFeaturedProject(result);
      projectUploadForm.reset();
      projectUploadStatus.textContent = "Project uploaded and added to Featured Projects.";
    } catch (error) {
      console.error("Could not upload featured project.", error);
      projectUploadStatus.textContent = `Upload failed: ${error.message}`;
    } finally {
      submitButton.disabled = false;
    }
  });
}
