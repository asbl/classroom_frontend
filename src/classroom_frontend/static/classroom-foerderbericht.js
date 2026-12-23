const printButton = document.querySelector("nav button");
printButton.hidden = false;
printButton.addEventListener("click", () => window.print());
