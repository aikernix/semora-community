<template>
  <svg viewBox="0 0 460 290" fill="none" aria-hidden="true" class="illustration">
    <defs>
      <linearGradient id="kc-cover" x2=".8" y2="1">
        <stop stop-color="#8db8ff"/><stop offset="1" stop-color="#2355db"/>
      </linearGradient>
      <linearGradient id="kc-paper" x2="1" y2=".15">
        <stop stop-color="#fff"/><stop offset=".86" stop-color="#ecf5ff"/><stop offset="1" stop-color="#bfd7ff"/>
      </linearGradient>
      <linearGradient id="kc-light" x2="0" y2="1">
        <stop stop-color="#72ceff" stop-opacity="0"/><stop offset="1" stop-color="#74ccff"/>
      </linearGradient>
      <g id="kc-leaf">
        <path d="M230 244Q172 218 91 222L80 118Q162 109 230 157Z" fill="url(#kc-cover)" stroke="#2765df" stroke-width="2"/>
        <path d="M230 236Q178 205 98 212L90 113Q168 107 230 157Z" fill="#ccddff" stroke="#608fff"/>
        <path d="M230 232Q173 199 105 205L102 103Q172 103 230 154Z" fill="white" stroke="#92b5ff"/>
        <path d="M230 229Q188 193 115 196V94Q183 95 230 151Z" fill="url(#kc-paper)" stroke="#9fbeff"/>
        <path d="M134 125Q177 128 207 155M134 140Q177 143 207 169M134 155Q171 157 192 175" stroke="#b6d1ff" stroke-width="5" stroke-linecap="round"/>
      </g>
      <path id="kc-star" d="M0 -15Q2 -2 13 0Q2 2 0 15Q-2 2 -13 0Q-2 -2 0 -15"/>
    </defs>
    <ellipse cx="230" cy="241" rx="145" ry="14" fill="#477bf4" opacity=".14"/>
    <g stroke="#8db7fc" stroke-dasharray="4 5">
      <ellipse cx="230" cy="151" rx="205" ry="77" transform="rotate(-16 230 151)"/>
      <ellipse cx="230" cy="151" rx="194" ry="83" transform="rotate(19 230 151)"/>
    </g>
    <use href="#kc-leaf"/><use href="#kc-leaf" transform="translate(460) scale(-1 1)"/>
    <path d="M186 61L230 210L274 61" fill="url(#kc-light)" opacity=".45"/>
    <path d="M301 189l16 -3v41l-8 -6 -8 9Z" fill="#3568ed"/>
    <g class="floating">
      <g transform="translate(142 41) rotate(-16 24 32)">
        <rect width="51" height="63" rx="9" fill="white" stroke="#abc9ff"/>
        <path d="M12 16h12" stroke="#3c78ed" stroke-width="6" stroke-linecap="round"/>
        <path d="M12 30h27M12 39h27M12 48h17" stroke="#aecbff" stroke-width="4" stroke-linecap="round"/>
      </g>
      <g transform="translate(274 37) rotate(15 27 27)">
        <rect width="54" height="54" rx="13" fill="url(#kc-cover)"/>
        <path d="M14 29v9M27 15v23M40 23v15" stroke="white" stroke-width="6" stroke-linecap="round"/>
      </g>
      <use href="#kc-star" transform="translate(233 96) scale(1.8)" fill="#467fff"/>
      <use href="#kc-star" x="254" y="70" fill="#7cafff"/>
    </g>
    <use href="#kc-star" x="68" y="84" fill="#739eff"/>
    <use href="#kc-star" x="387" y="177" fill="#6899ff"/>
    <circle cx="409" cy="96" r="6" fill="#5ecbc9"/><circle cx="44" cy="171" r="5" fill="#6a99fb"/>
  </svg>
</template>
<style scoped>
.illustration{width:100%;display:block}
@media(prefers-reduced-motion:no-preference){
  .floating{animation:float 5s ease-in-out infinite}
  @keyframes float{50%{transform:translateY(-6px)}}
}
</style>
