const dialog = document.querySelector("#applied");
dialog.close();
dialog.showModal();
history.replaceState(null, "", "/rules");
